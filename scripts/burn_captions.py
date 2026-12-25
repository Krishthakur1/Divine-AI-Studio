"""Format a clip to 9:16 vertical Reel, normalize audio, apply optional LUT, and burn ASS captions."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from media_utils import (
    EXPORT_DIR,
    PROJECT_ROOT,
    build_encode_args,
    ensure_not_raw_overwrite,
    escape_ffmpeg_filter_path,
    get_ffmpeg,
    has_audio_stream,
    has_video_stream,
    load_export_preset,
    load_style,
    run_cmd,
    validate_output_video,
)


def build_video_filter(
    style: dict,
    bg_mode: str,
    ass_path: Path | None = None,
    lut_path: Path | None = None,
) -> tuple[str, bool]:
    """Return (filter_expr, is_complex)."""
    canvas = style.get("canvas", {})
    w = int(canvas.get("width", 1080))
    h = int(canvas.get("height", 1920))
    fps = int(canvas.get("fps", 30))
    blur_sigma = int(canvas.get("blur_strength", 24))

    post: list[str] = ["setsar=1", f"fps={fps}"]
    if lut_path:
        post.append(f"lut3d=file='{escape_ffmpeg_filter_path(lut_path)}'")
    if ass_path:
        post.append(f"ass=filename='{escape_ffmpeg_filter_path(ass_path)}'")
    post_chain = ",".join(post)

    if bg_mode == "blur":
        expr = (
            f"[0:v]split=2[bg][fg];"
            f"[bg]scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h},gblur=sigma={blur_sigma}[bgb];"
            f"[fg]scale={w}:{h}:force_original_aspect_ratio=decrease[fgs];"
            f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2,{post_chain}[outv]"
        )
        return expr, True

    # Default: center crop to fill 9:16
    expr = (
        f"scale={w}:{h}:force_original_aspect_ratio=increase,"
        f"crop={w}:{h},{post_chain}"
    )
    return expr, False


def render_reel(
    input_path: Path,
    output_path: Path,
    ass_path: Path | None = None,
    style_path: Path | None = None,
    bg_mode: str | None = None,
    preset_name: str | None = None,
    normalize_audio: bool = True,
) -> Path:
    input_path = Path(input_path)
    output_path = Path(output_path)
    ensure_not_raw_overwrite(output_path)
    if input_path.resolve() == output_path.resolve():
        raise ValueError(f"Safety block: output path must not overwrite input file ({input_path}).")
    if not input_path.is_file():
        raise FileNotFoundError(f"Input video not found: {input_path}")
    if not has_video_stream(input_path):
        raise ValueError(f"Input has no video stream for FFmpeg render: {input_path}")

    style = load_style(style_path)
    preset = load_export_preset(preset_name)
    mode = bg_mode or style.get("canvas", {}).get("background_mode", "crop")

    lut_cfg = style.get("color_lut")
    lut_path = None
    if lut_cfg:
        cand = Path(lut_cfg)
        lut_path = cand if cand.is_absolute() else PROJECT_ROOT / cand
        if not lut_path.is_file():
            raise FileNotFoundError(f"Configured color_lut not found: {lut_path}")

    vf_expr, is_complex = build_video_filter(style, bg_mode=mode, ass_path=ass_path, lut_path=lut_path)

    base_cmd = [get_ffmpeg(), "-y", "-hide_banner", "-i", str(input_path)]
    if is_complex:
        base_cmd += ["-filter_complex", vf_expr, "-map", "[outv]"]
        if has_audio_stream(input_path):
            base_cmd += ["-map", "0:a"]
    else:
        base_cmd += ["-vf", vf_expr]

    if normalize_audio and has_audio_stream(input_path):
        aud = style.get("audio", {})
        i_val = aud.get("target_lufs", -14.0)
        tp_val = aud.get("true_peak_db", -1.5)
        lra_val = aud.get("loudness_range", 11.0)
        base_cmd += ["-af", f"loudnorm=I={i_val}:TP={tp_val}:LRA={lra_val}"]

    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [*base_cmd, *build_encode_args(preset), str(output_path)]
    try:
        run_cmd(cmd, timeout=600)
    except Exception as exc:
        if preset.get("video_codec") == "h264_nvenc":
            print(f"NVENC encode failed ({exc}); falling back to CPU libx264 (reel_h264)...")
            cpu_preset = load_export_preset("reel_h264")
            cpu_cmd = [*base_cmd, *build_encode_args(cpu_preset), str(output_path)]
            run_cmd(cpu_cmd, timeout=900)
        else:
            raise
    validate_output_video(output_path, require_instagram_spec=True)
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Format clip to 9:16 and optionally burn ASS captions.")
    parser.add_argument("input", type=Path, help="Input video file.")
    parser.add_argument("-o", "--output", type=Path, help="Output video path (default: Export/<stem>_reel.mp4).")
    parser.add_argument("--ass", type=Path, default=None, help="ASS subtitle file to burn in.")
    parser.add_argument("--bg", choices=["crop", "blur"], default=None, help="9:16 framing mode.")
    parser.add_argument("--preset", default=None, help="Export preset name (reel_h264, reel_nvenc, draft, master).")
    parser.add_argument("--style", type=Path, default=None, help="Custom style JSON path.")
    parser.add_argument("--no-loudnorm", action="store_true", help="Skip audio loudness normalization.")
    args = parser.parse_args()

    out = args.output or (EXPORT_DIR / f"{args.input.stem}_reel.mp4")
    render_reel(
        args.input,
        out,
        ass_path=args.ass,
        style_path=args.style,
        bg_mode=args.bg,
        preset_name=args.preset,
        normalize_audio=not args.no_loudnorm,
    )
    print(f"Rendered Reel: {out}")


if __name__ == "__main__":
    main()
