"""Compose vertical 9:16 visual track with B-roll cuts, cinematic zooms, and xfade transitions.

Supports:
- Mixing video B-roll clips and still images (animated with smooth Ken Burns zoom)
- Alternating cinematic punch-in / zoom-out motion
- Smooth FFmpeg xfade transitions between segments (fade, wipeleft, zoomin, slideup, etc.)
- Exporting a silent 1080x1920 video bed ready to pair with your original voice + Remotion/ASS captions.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from media_utils import (
    IMAGE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    build_encode_args,
    cleanup_job_dir,
    create_job_dir,
    ensure_not_raw_overwrite,
    ensure_work_dir,
    get_duration,
    get_ffmpeg,
    has_video_stream,
    load_export_preset,
    run_cmd,
    validate_output_video,
)

SUPPORTED_TRANSITIONS = [
    "fade", "fadeblack", "wipeleft", "wiperight", "slideup", "slidedown",
    "smoothleft", "smoothright", "circleopen", "zoomin",
]


def render_segment(
    source: Path,
    seg_out: Path,
    duration_s: float,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    zoom_style: str = "in",
    bg_mode: str = "crop",
) -> Path:
    """Render one normalized 9:16 silent segment with optional cinematic zoom."""
    frames = max(1, int(round(duration_s * fps)))
    is_img = source.suffix.lower() in IMAGE_EXTENSIONS

    if zoom_style == "in":
        z_expr = "min(zoom+0.0018,1.14)"
    elif zoom_style == "out":
        z_expr = "if(eq(on,1),1.14,max(zoom-0.0018,1.0))"
    else:
        z_expr = "1.0"

    if is_img:
        vf = (
            f"scale={width * 2}:{height * 2}:force_original_aspect_ratio=increase,"
            f"crop={width * 2}:{height * 2},"
            f"zoompan=z='{z_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d={frames}:s={width}x{height}:fps={fps},setsar=1,format=yuv420p"
        )
        cmd = [
            get_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
            "-loop", "1", "-i", str(source),
            "-t", f"{duration_s:.3f}",
            "-vf", vf,
            "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            str(seg_out),
        ]
    else:
        if bg_mode == "blur":
            fc = (
                f"[0:v]split=2[bg][fg];"
                f"[bg]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},gblur=sigma=22[bgb];"
                f"[fg]scale={width}:{height}:force_original_aspect_ratio=decrease[fgs];"
                f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2,fps={fps},setsar=1,format=yuv420p[outv]"
            )
            cmd = [
                get_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
                "-stream_loop", "-1", "-i", str(source),
                "-t", f"{duration_s:.3f}",
                "-filter_complex", fc, "-map", "[outv]",
                "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                str(seg_out),
            ]
        else:
            scale_crop = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
            if zoom_style in {"in", "out"}:
                if zoom_style == "in":
                    scale_expr = f"1+0.12*min(t/{max(duration_s, 0.1):.3f}\\,1)"
                else:
                    scale_expr = f"1.12-0.12*min(t/{max(duration_s, 0.1):.3f}\\,1)"
                vf = (
                    f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                    f"crop={width}:{height},"
                    f"scale=w='trunc({width}*({scale_expr})/2)*2':h='trunc({height}*({scale_expr})/2)*2':eval=frame,"
                    f"crop={width}:{height}:(iw-{width})/2:(ih-{height})/2,"
                    f"fps={fps},setsar=1,format=yuv420p"
                )
            else:
                vf = f"{scale_crop},fps={fps},setsar=1,format=yuv420p"
            cmd = [
                get_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
                "-stream_loop", "-1", "-i", str(source),
                "-t", f"{duration_s:.3f}",
                "-vf", vf,
                "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                str(seg_out),
            ]
    run_cmd(cmd, timeout=180)
    return seg_out


def compose_broll_track(
    clips: list[Path],
    total_duration_s: float,
    output_path: Path,
    shot_duration_s: float = 3.5,
    transition: str = "fade",
    transition_s: float = 0.35,
    cinematic_zoom: bool = True,
    bg_mode: str = "crop",
    preset_name: str = "draft",
) -> tuple[Path, list[float]]:
    """Build a 9:16 B-roll visual bed matching total_duration_s.

    Returns (output_video_path, cut_timestamps_s) so SFX can trigger on cuts!
    """
    ensure_not_raw_overwrite(output_path)
    valid: list[Path] = []
    for c in clips:
        if not c.is_file():
            continue
        ext = c.suffix.lower()
        if ext in VIDEO_EXTENSIONS:
            if has_video_stream(c):
                valid.append(c)
        elif ext in IMAGE_EXTENSIONS:
            valid.append(c)
    if not valid:
        raise ValueError("No valid B-roll videos or images found.")

    if transition != "none" and transition not in SUPPORTED_TRANSITIONS:
        transition = "fade"

    shot_len = max(1.2, float(shot_duration_s))
    trans_d = min(float(transition_s), shot_len * 0.35) if transition != "none" else 0.0

    # Calculate enough segments to cover total_duration_s without truncating long videos
    num_shots = 1
    while num_shots * shot_len - (num_shots - 1) * trans_d < total_duration_s:
        num_shots += 1

    tmp_job = create_job_dir("broll")
    try:
        seg_files: list[Path] = []
        for i in range(num_shots):
            src = valid[i % len(valid)]
            z_mode = ("in" if i % 2 == 0 else "out") if cinematic_zoom else "none"
            seg_path = tmp_job / f"seg_{i:02d}.mp4"
            render_segment(src, seg_path, duration_s=shot_len, zoom_style=z_mode, bg_mode=bg_mode)
            seg_files.append(seg_path)

        cut_times: list[float] = []
        if len(seg_files) == 1:
            filter_expr = f"[0:v]trim=0:{total_duration_s:.3f},setpts=PTS-STARTPTS[outv]"
        elif trans_d <= 0:
            inputs_lbl = "".join(f"[{i}:v]" for i in range(len(seg_files)))
            filter_expr = f"{inputs_lbl}concat=n={len(seg_files)}:v=1:a=0,trim=0:{total_duration_s:.3f},setpts=PTS-STARTPTS[outv]"
            cut_times = [round((i + 1) * shot_len, 3) for i in range(len(seg_files) - 1)]
        else:
            parts: list[str] = []
            prev = "[0:v]"
            offset = shot_len - trans_d
            for i in range(1, len(seg_files)):
                out_lbl = f"[xf{i}]" if i < len(seg_files) - 1 else "[xf_end]"
                parts.append(
                    f"{prev}[{i}:v]xfade=transition={transition}:duration={trans_d:.3f}:offset={offset:.3f}{out_lbl}"
                )
                cut_times.append(round(offset, 3))
                prev = out_lbl
                offset += shot_len - trans_d
            parts.append(f"[xf_end]trim=0:{total_duration_s:.3f},setpts=PTS-STARTPTS[outv]")
            filter_expr = ";\n".join(parts)

        filter_file = tmp_job / "broll_compose.filter"
        filter_file.write_text(filter_expr, encoding="utf-8")

        cmd: list[str] = [get_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error"]
        for sf in seg_files:
            cmd += ["-i", str(sf)]

        preset = load_export_preset(preset_name)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        cmd += [
            "-/filter_complex", str(filter_file),
            "-map", "[outv]",
            "-an",
            *build_encode_args(preset, include_audio=False),
            str(output_path),
        ]
        run_cmd(cmd, timeout=600)
        validate_output_video(output_path)
        actual_dur = get_duration(output_path)
        if actual_dur + 0.25 < total_duration_s:
            raise RuntimeError(
                f"B-roll track ({actual_dur:.2f}s) is shorter than target narration ({total_duration_s:.2f}s)."
            )
        cut_times = [t for t in cut_times if t < total_duration_s - 0.1]
        return output_path, cut_times
    finally:
        cleanup_job_dir(tmp_job)


def main() -> None:
    parser = argparse.ArgumentParser(description="Compose 9:16 B-roll visual bed with zooms & transitions.")
    parser.add_argument("clips", nargs="+", type=Path, help="Video/image B-roll files.")
    parser.add_argument("--duration", type=float, required=True, help="Target duration in seconds.")
    parser.add_argument("-o", "--output", type=Path, default=None)
    parser.add_argument("--shot-duration", type=float, default=3.5)
    parser.add_argument("--transition", default="fade", choices=SUPPORTED_TRANSITIONS + ["none"])
    parser.add_argument("--transition-s", type=float, default=0.35)
    parser.add_argument("--no-zoom", action="store_true")
    args = parser.parse_args()

    out = args.output or (ensure_work_dir() / "broll_bed.mp4")
    path, cuts = compose_broll_track(
        args.clips,
        total_duration_s=args.duration,
        output_path=out,
        shot_duration_s=args.shot_duration,
        transition=args.transition,
        transition_s=args.transition_s,
        cinematic_zoom=not args.no_zoom,
    )
    print(f"Composed B-roll track: {path} (cuts at: {cuts})")


if __name__ == "__main__":
    main()
