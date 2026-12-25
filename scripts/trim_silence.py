"""Voice-preserving silence removal for BOTH video clips and audio-only voice notes.

Never alters pitch, speed, or timbre of kept speech — only cuts silent dead air.
Never modifies or deletes the original file in Raw/.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from media_utils import (
    build_encode_args,
    cleanup_job_dir,
    create_job_dir,
    ensure_not_raw_overwrite,
    ensure_work_dir,
    get_duration,
    get_ffmpeg,
    has_audio_stream,
    is_audio_only,
    load_export_preset,
    load_style,
    run_cmd,
    validate_audio_file,
    validate_output_video,
)

SILENCE_START_RE = re.compile(r"silence_start:\s*(-?\d+(?:\.\d+)?)")
SILENCE_END_RE = re.compile(r"silence_end:\s*(-?\d+(?:\.\d+)?)")


def detect_silence_ranges(
    input_path: Path,
    noise_db: float,
    min_silence: float,
) -> list[tuple[float, float]]:
    cmd = [
        get_ffmpeg(),
        "-hide_banner",
        "-i",
        str(input_path),
        "-af",
        f"silencedetect=noise={noise_db}dB:d={min_silence}",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(
        cmd,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        timeout=180,
    )
    silences: list[tuple[float, float]] = []
    current_start: float | None = None
    for line in proc.stderr.splitlines():
        sm = SILENCE_START_RE.search(line)
        if sm:
            current_start = max(0.0, float(sm.group(1)))
            continue
        em = SILENCE_END_RE.search(line)
        if em and current_start is not None:
            silences.append((current_start, float(em.group(1))))
            current_start = None
    if current_start is not None:
        silences.append((current_start, get_duration(input_path)))
    return silences


def compute_keep_segments(
    duration: float,
    silences: list[tuple[float, float]],
    padding: float,
    min_keep: float = 0.08,
) -> list[tuple[float, float]]:
    if not silences:
        return [(0.0, duration)]

    raw_keep: list[tuple[float, float]] = []
    cursor = 0.0
    for s_start, s_end in sorted(silences):
        seg_end = min(duration, s_start + padding)
        if seg_end > cursor:
            raw_keep.append((cursor, seg_end))
        cursor = max(cursor, s_end - padding)
    if cursor < duration:
        raw_keep.append((cursor, duration))

    merged: list[tuple[float, float]] = []
    for start, end in raw_keep:
        start = max(0.0, start)
        end = min(duration, end)
        if end - start < min_keep:
            continue
        if merged and start <= merged[-1][1] + 0.04:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def trim_silence(
    input_path: Path,
    output_path: Path,
    noise_db: float = -35.0,
    min_silence: float = 0.45,
    padding: float = 0.08,
    preset_name: str | None = None,
    edl_path: Path | None = None,
) -> dict:
    ensure_not_raw_overwrite(output_path)
    if Path(input_path).resolve() == Path(output_path).resolve():
        raise ValueError(f"Safety block: output path must not overwrite input file ({input_path}).")
    if not has_audio_stream(input_path):
        raise ValueError(f"Input has no audio stream: {input_path}")

    duration = get_duration(input_path)
    silences = detect_silence_ranges(input_path, noise_db=noise_db, min_silence=min_silence)
    keep = compute_keep_segments(duration, silences, padding=padding)

    if not keep:
        raise RuntimeError(
            "Entire recording was detected as silence. Try lowering the noise threshold "
            "(e.g. -45 dB instead of -35 dB)."
        )

    kept_dur = sum(e - s for s, e in keep)
    report = {
        "input": str(input_path),
        "output": str(output_path),
        "audio_only": is_audio_only(input_path),
        "original_duration_s": round(duration, 3),
        "kept_duration_s": round(kept_dur, 3),
        "removed_duration_s": round(max(0.0, duration - kept_dur), 3),
        "segments_kept": [[round(s, 3), round(e, 3)] for s, e in keep],
    }

    if edl_path:
        edl_path.parent.mkdir(parents=True, exist_ok=True)
        edl_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    tmp_job = create_job_dir("trim")
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        audio_mode = is_audio_only(input_path) or output_path.suffix.lower() in {".wav", ".m4a", ".mp3", ".flac"}

        filter_parts: list[str] = []
        concat_inputs: list[str] = []
        if audio_mode:
            for idx, (start, end) in enumerate(keep):
                filter_parts.append(f"[0:a]atrim=start={start:.4f}:end={end:.4f},asetpts=PTS-STARTPTS[a{idx}]")
                concat_inputs.append(f"[a{idx}]")
            filter_parts.append(f"{''.join(concat_inputs)}concat=n={len(keep)}:v=0:a=1[outa]")

            filter_script = tmp_job / "trim.filter"
            filter_script.write_text(";\n".join(filter_parts), encoding="utf-8")

            # Keep lossless PCM WAV so original voice quality is untouched!
            audio_codec = ["-c:a", "pcm_s16le", "-ar", "48000"] if output_path.suffix.lower() == ".wav" else ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
            cmd = [
                get_ffmpeg(),
                "-y",
                "-hide_banner",
                "-i",
                str(input_path),
                "-/filter_complex",
                str(filter_script),
                "-map",
                "[outa]",
                *audio_codec,
                str(output_path),
            ]
            run_cmd(cmd, timeout=300)
            validate_audio_file(output_path)
            return report

        for idx, (start, end) in enumerate(keep):
            filter_parts.append(f"[0:v]trim=start={start:.4f}:end={end:.4f},setpts=PTS-STARTPTS[v{idx}]")
            filter_parts.append(f"[0:a]atrim=start={start:.4f}:end={end:.4f},asetpts=PTS-STARTPTS[a{idx}]")
            concat_inputs.append(f"[v{idx}][a{idx}]")
        filter_parts.append(f"{''.join(concat_inputs)}concat=n={len(keep)}:v=1:a=1[outv][outa]")

        filter_script = tmp_job / "trim.filter"
        filter_script.write_text(";\n".join(filter_parts), encoding="utf-8")

        preset = load_export_preset(preset_name)
        cmd = [
            get_ffmpeg(),
            "-y",
            "-hide_banner",
            "-i",
            str(input_path),
            "-/filter_complex",
            str(filter_script),
            "-map",
            "[outv]",
            "-map",
            "[outa]",
            *build_encode_args(preset),
            str(output_path),
        ]
        run_cmd(cmd, timeout=600)
        validate_output_video(output_path)
        if not has_audio_stream(output_path):
            raise RuntimeError(f"Trimmed video lost its audio stream: {output_path}")
        return report
    finally:
        cleanup_job_dir(tmp_job)


def main() -> None:
    style = load_style()
    defaults = style.get("silence_trim", {})

    parser = argparse.ArgumentParser(description="Remove dead-air silences (video or voice note).")
    parser.add_argument("input", type=Path, help="Input video or audio file.")
    parser.add_argument("-o", "--output", type=Path, help="Output path (default: work/<stem>_trimmed.<wav|mp4>).")
    parser.add_argument("--noise-db", type=float, default=defaults.get("noise_threshold_db", -35))
    parser.add_argument("--min-silence", type=float, default=defaults.get("min_silence_duration", 0.45))
    parser.add_argument("--padding", type=float, default=defaults.get("padding_seconds", 0.08))
    parser.add_argument("--preset", default="draft", help="Export preset for video inputs.")
    args = parser.parse_args()

    work = ensure_work_dir()
    default_ext = ".wav" if is_audio_only(args.input) else ".mp4"
    out = args.output or (work / f"{args.input.stem}_trimmed{default_ext}")
    edl = work / f"{args.input.stem}.edl.json"
    report = trim_silence(
        args.input,
        out,
        noise_db=args.noise_db,
        min_silence=args.min_silence,
        padding=args.padding,
        preset_name=args.preset,
        edl_path=edl,
    )
    print(
        f"Trimmed {report['original_duration_s']}s -> {report['kept_duration_s']}s "
        f"(removed {report['removed_duration_s']}s across {len(report['segments_kept'])} kept segments)."
    )
    print(f"Saved: {out} (EDL: {edl})")


if __name__ == "__main__":
    main()
