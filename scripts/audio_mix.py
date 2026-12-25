"""Voice-preserving audio mixer: keeps original voice untouched while adding ducked music & SFX.

Features:
- Optionally matches loudness to -14 LUFS (never forced when normalize_lufs is None).
- Mixes background music looped/trimmed to voice duration with automatic sidechain speech ducking.
- Places sound effects (whoosh/pop/hit) at validated timestamps without negative delays or clipping.
- Never overwrites the original voice file or files inside Raw/.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from media_utils import (
    cleanup_job_dir,
    create_job_dir,
    ensure_not_raw_overwrite,
    ensure_work_dir,
    get_duration,
    get_ffmpeg,
    has_audio_stream,
    run_cmd,
    validate_audio_file,
)


def _clamp_float(val: Any, low: float, high: float, default: float) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, num))


def mix_audio(
    voice_path: Path,
    output_path: Path,
    music_path: Path | None = None,
    music_volume: float = 0.16,
    ducking: bool = True,
    ducking_intensity: float = 0.65,
    sfx_events: list[dict[str, Any]] | None = None,
    normalize_lufs: float | None = None,
    fade_in_s: float = 0.4,
    fade_out_s: float = 1.5,
    warnings_out: list[str] | None = None,
) -> Path:
    """Mix original voice with optional background music + SFX events into a 48 kHz WAV."""
    voice_path = Path(voice_path)
    output_path = Path(output_path)

    if not voice_path.is_file():
        raise FileNotFoundError(f"Voice file not found: {voice_path}")
    ensure_not_raw_overwrite(output_path)
    if output_path.resolve() == voice_path.resolve():
        raise ValueError(f"Safety block: output path must not overwrite the source voice file ({voice_path}).")
    if not has_audio_stream(voice_path):
        raise ValueError(f"Voice file has no audio stream: {voice_path}")

    duration = get_duration(voice_path)
    if duration <= 0:
        raise ValueError(f"Could not determine duration of voice file: {voice_path}")

    bgm_vol = _clamp_float(music_volume, 0.0, 2.0, 0.16)
    duck_amt = _clamp_float(ducking_intensity, 0.1, 1.0, 0.65)
    fade_in = max(0.0, min(float(fade_in_s), duration * 0.4))
    fade_out = max(0.0, min(float(fade_out_s), duration * 0.5))

    inputs: list[str] = ["-i", str(voice_path)]
    input_count = 1
    filters: list[str] = []

    # Prepare voice branch (keep unchanged except resampling to 48k stereo for clean mixing)
    voice_chain = "aformat=sample_rates=48000:channel_layouts=stereo"
    if normalize_lufs is not None:
        lufs_val = _clamp_float(normalize_lufs, -30.0, -5.0, -14.0)
        voice_chain += f",loudnorm=I={lufs_val}:TP=-1.5:LRA=11.0"
    filters.append(f"[0:a]{voice_chain}[v_raw]")

    mix_labels: list[str] = ["[v_main]"]
    has_music = False
    if music_path:
        mp = Path(music_path)
        if mp.is_file() and has_audio_stream(mp) and bgm_vol > 0.0:
            has_music = True
            music_idx = input_count
            input_count += 1
            inputs += ["-stream_loop", "-1", "-i", str(mp)]

            bgm_parts = [
                f"[{music_idx}:a]atrim=0:{duration:.4f}",
                "asetpts=PTS-STARTPTS",
                "aformat=sample_rates=48000:channel_layouts=stereo",
                f"volume={bgm_vol:.3f}",
            ]
            if fade_in >= 0.05:
                bgm_parts.append(f"afade=t=in:st=0:d={fade_in:.3f}")
            if fade_out >= 0.05:
                fade_start = max(0.0, duration - fade_out)
                bgm_parts.append(f"afade=t=out:st={fade_start:.3f}:d={fade_out:.3f}")

            filters.append(",".join(bgm_parts) + "[bgm_raw]")

            if ducking:
                # Map ducking_intensity (0.1..1.0) to sidechaincompress ratio (2..12) & threshold (0.06..0.015)
                sc_ratio = round(2.0 + duck_amt * 10.0, 1)
                sc_thresh = round(0.06 - duck_amt * 0.045, 4)
                # Split voice: [v_main] goes to final mix unchanged, [v_sc] triggers music ducking
                filters.append("[v_raw]asplit=2[v_main][v_sc]")
                filters.append(
                    f"[bgm_raw][v_sc]sidechaincompress="
                    f"threshold={sc_thresh}:ratio={sc_ratio}:attack=25:release=320:makeup=1[bgm_ducked]"
                )
                mix_labels.append("[bgm_ducked]")
            else:
                filters.append("[v_raw]anull[v_main]")
                mix_labels.append("[bgm_raw]")
        else:
            msg = f"Background music skipped (missing or silent): {mp}"
            if warnings_out is not None:
                warnings_out.append(msg)
            filters.append("[v_raw]anull[v_main]")
    else:
        filters.append("[v_raw]anull[v_main]")

    # Optional SFX events: [{"path": "...", "time": 1.5, "volume": 0.65}]
    for i, ev in enumerate(sfx_events or []):
        raw_p = ev.get("path")
        if not raw_p:
            continue
        sp = Path(raw_p)
        if not sp.is_file() or not has_audio_stream(sp):
            if warnings_out is not None:
                warnings_out.append(f"SFX skipped (missing or silent): {sp}")
            continue
        try:
            t_sec = float(ev.get("time", 0.0))
        except (TypeError, ValueError):
            t_sec = 0.0
        if t_sec < 0.0:
            if warnings_out is not None:
                warnings_out.append(f"SFX timestamp {t_sec}s clamped to 0.0s.")
            t_sec = 0.0
        if t_sec >= duration:
            if warnings_out is not None:
                warnings_out.append(f"SFX at {t_sec:.2f}s skipped (beyond {duration:.2f}s duration).")
            continue
        vol = _clamp_float(ev.get("volume", 0.65), 0.0, 2.0, 0.65)
        if vol <= 0.0:
            continue

        sfx_idx = input_count
        input_count += 1
        inputs += ["-i", str(sp)]
        delay_ms = max(0, int(round(t_sec * 1000)))
        lbl = f"[sfx{i}]"
        filters.append(
            f"[{sfx_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"volume={vol:.3f},adelay={delay_ms}|{delay_ms},apad=whole_dur={duration:.4f},"
            f"atrim=0:{duration:.4f}{lbl}"
        )
        mix_labels.append(lbl)

    if len(mix_labels) == 1:
        filters.append("[v_main]anull[outa]")
    else:
        # normalize=0 prevents amix from attenuating the original voice; alimiter prevents clipping
        filters.append(
            f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:dropout_transition=2:normalize=0,"
            f"alimiter=limit=0.95[outa]"
        )

    tmp_job = create_job_dir("audiomix")
    try:
        filter_file = tmp_job / "audiomix.filter"
        filter_file.write_text(";\n".join(filters), encoding="utf-8")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            get_ffmpeg(),
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            *inputs,
            "-/filter_complex",
            str(filter_file),
            "-map",
            "[outa]",
            "-c:a",
            "pcm_s16le",
            "-ar",
            "48000",
            str(output_path),
        ]
        run_cmd(cmd, timeout=300)
        validate_audio_file(output_path)
        mixed_dur = get_duration(output_path)
        if abs(mixed_dur - duration) > 0.35 and warnings_out is not None:
            warnings_out.append(
                f"Mixed audio duration ({mixed_dur:.2f}s) differs from voice duration ({duration:.2f}s)."
            )
        return output_path
    finally:
        cleanup_job_dir(tmp_job)


def main() -> None:
    parser = argparse.ArgumentParser(description="Mix original voice with ducked background music and SFX.")
    parser.add_argument("voice", type=Path, help="Input voice file (video or audio).")
    parser.add_argument("-o", "--output", type=Path, default=None, help="Output WAV path.")
    parser.add_argument("--music", type=Path, default=None, help="Background music track.")
    parser.add_argument("--music-volume", type=float, default=0.16, help="Music gain (0.0-2.0).")
    parser.add_argument("--no-ducking", action="store_true", help="Disable sidechain ducking.")
    parser.add_argument("--sfx-json", type=Path, default=None, help="JSON list of {path, time, volume}.")
    parser.add_argument("--lufs", type=float, default=None, help="Optional target LUFS (omit to skip loudnorm).")
    args = parser.parse_args()

    out = args.output or (ensure_work_dir() / f"{args.voice.stem}_mixed.wav")
    sfx = json.loads(args.sfx_json.read_text(encoding="utf-8")) if args.sfx_json else None
    warnings: list[str] = []
    mix_audio(
        args.voice,
        out,
        music_path=args.music,
        music_volume=args.music_volume,
        ducking=not args.no_ducking,
        sfx_events=sfx,
        normalize_lufs=args.lufs,
        warnings_out=warnings,
    )
    for w in warnings:
        print(f"Warning: {w}")
    print(f"Mixed audio saved: {out}")


if __name__ == "__main__":
    main()
