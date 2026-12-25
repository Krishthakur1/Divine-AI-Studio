"""End-to-end CLI Reel pipeline: inspect -> trim silence -> transcribe -> 9:16 + captions -> Export."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from burn_captions import render_reel
from inspect_media import summarize
from media_utils import (
    EXPORT_DIR,
    cleanup_job_dir,
    create_job_dir,
    ensure_not_raw_overwrite,
    ensure_work_dir,
    has_audio_stream,
    has_video_stream,
    load_style,
    validate_output_video,
)
from transcribe import transcribe_media
from trim_silence import trim_silence


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a finished 9:16 Reel from a raw clip.")
    parser.add_argument("input", type=Path, help="Input video file (e.g. Raw/clip.mp4).")
    parser.add_argument("-o", "--output", type=Path, default=None, help="Output file (default: Export/<stem>_reel.mp4).")
    parser.add_argument("--no-trim", action="store_true", help="Skip automatic silence removal.")
    parser.add_argument("--no-captions", action="store_true", help="Skip Whisper transcription and captions.")
    parser.add_argument("--bg", choices=["crop", "blur"], default=None, help="9:16 framing mode.")
    parser.add_argument("--model", default="base", help="Whisper model size (tiny, base, small, medium).")
    parser.add_argument("--language", default=None, help="Optional ISO language code (auto, en, hi).")
    parser.add_argument(
        "--script",
        default="roman_hinglish",
        choices=["roman_hinglish", "devanagari_hinglish", "original"],
        help="Caption script preference.",
    )
    parser.add_argument("--preset", default=None, help="Export preset (reel_h264, reel_nvenc, draft, master).")
    parser.add_argument("--style", type=Path, default=None, help="Style JSON path.")
    parser.add_argument("--no-loudnorm", action="store_true", help="Skip -14 LUFS loudness normalization.")
    args = parser.parse_args()

    input_path = args.input.resolve()
    if not input_path.is_file():
        raise FileNotFoundError(f"Input file not found: {input_path}")
    if not has_video_stream(input_path):
        raise ValueError(
            f"CLI make_reel.py requires a video input with a video stream: {input_path}. "
            "For audio-only voice notes, use the Gradio UI (app/ui.py) or render_remotion.py."
        )

    out_path = (args.output or (EXPORT_DIR / f"{input_path.stem}_reel.mp4")).resolve()
    ensure_not_raw_overwrite(out_path)

    style = load_style(args.style)
    work = ensure_work_dir()
    info = summarize(input_path)
    print(f"[1/4] Source: {input_path.name} ({info['duration_s']}s)")

    tmp_job = create_job_dir("cli_reel")
    try:
        working_video = input_path
        audio_ok = has_audio_stream(input_path)

        if not args.no_trim and audio_ok:
            st = style.get("silence_trim", {})
            trimmed = tmp_job / f"{input_path.stem}_trimmed.mp4"
            edl = work / f"{input_path.stem}.edl.json"
            print("[2/4] Trimming dead-air silences...")
            report = trim_silence(
                input_path,
                trimmed,
                noise_db=st.get("noise_threshold_db", -35),
                min_silence=st.get("min_silence_duration", 0.45),
                padding=st.get("padding_seconds", 0.08),
                preset_name="draft",
                edl_path=edl,
            )
            print(
                f"      {report['original_duration_s']}s -> {report['kept_duration_s']}s "
                f"(removed {report['removed_duration_s']}s, EDL: {edl.name})"
            )
            working_video = trimmed
        else:
            reason = "no audio track" if not audio_ok else "disabled"
            print(f"[2/4] Skipping silence trim ({reason}).")

        ass_path: Path | None = None
        if not args.no_captions and audio_ok:
            print(f"[3/4] Transcribing with faster-whisper ({args.model}, script={args.script})...")
            tr = transcribe_media(
                working_video,
                model_size=args.model,
                language=args.language,
                style_path=args.style,
                caption_script=args.script,
                output_dir=work,
            )
            ass_path = Path(tr["ass"]) if tr["word_count"] > 0 else None
            print(f"      {tr['word_count']} words ({tr['language']}) on {tr['device']}")
        else:
            reason = "no audio track" if not audio_ok else "disabled"
            print(f"[3/4] Skipping captions ({reason}).")

        print(f"[4/4] Rendering 9:16 Reel -> {out_path}")
        render_reel(
            working_video,
            out_path,
            ass_path=ass_path,
            style_path=args.style,
            bg_mode=args.bg,
            preset_name=args.preset,
            normalize_audio=not args.no_loudnorm,
        )
        validate_output_video(out_path)
        print(f"Done! Export verified and saved to: {out_path}")
    finally:
        cleanup_job_dir(tmp_job)


if __name__ == "__main__":
    main()
