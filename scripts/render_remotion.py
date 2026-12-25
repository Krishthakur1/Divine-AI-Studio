"""Render a 9:16 Reel using Remotion (custom fonts, caption animations, 2D anime avatar, B-roll).

Stages assets in a unique per-job folder under remotion/public/_job/<job_id>/ (leaving Raw/ untouched),
invokes the local Remotion CLI directly (no runtime npx downloads), validates the output MP4,
and cleans up only that job's staging files.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from media_utils import (
    EXPORT_DIR,
    PROJECT_ROOT,
    cleanup_job_dir,
    create_job_dir,
    ensure_not_raw_overwrite,
    get_duration,
    get_remotion_cli,
    has_video_stream,
    validate_output_video,
)
from transcribe import normalize_words

REMOTION_DIR = PROJECT_ROOT / "remotion"
JOB_PUBLIC_ROOT = REMOTION_DIR / "public" / "_job"


def _resolve_font_family(font_name: str) -> str:
    """Wrap font names cleanly for CSS font-family."""
    clean = font_name.strip().strip('"').strip("'")
    if not clean:
        return '"Arial Black", "Segoe UI", system-ui, sans-serif'
    return f'"{clean}", "Arial Black", "Segoe UI", system-ui, sans-serif'


def render_with_remotion(
    output_path: Path,
    audio_path: Path,
    words: list[dict[str, Any]],
    title: str = "",
    video_bg_path: Path | None = None,
    avatar_dir: Path | None = None,
    lip_sync_data: dict[str, Any] | None = None,
    font_name: str = "Arial Black",
    font_size: int = 74,
    accent_color: str = "#FFD400",
    text_color: str = "#FFFFFF",
    caption_animation: str = "pop",
    words_per_chunk: int = 3,
    uppercase: bool = True,
    show_progress_bar: bool = True,
    show_safe_zones: bool = False,
) -> Path:
    output_path = Path(output_path)
    audio_path = Path(audio_path)

    ensure_not_raw_overwrite(output_path)
    if not audio_path.is_file():
        raise FileNotFoundError(f"Audio file not found for Remotion render: {audio_path}")

    duration_s = get_duration(audio_path)
    if duration_s <= 0:
        raise ValueError(f"Invalid audio duration ({duration_s}s) for: {audio_path}")

    if video_bg_path is not None:
        vbg = Path(video_bg_path)
        if not vbg.is_file():
            raise FileNotFoundError(f"Background video not found: {vbg}")
        if not has_video_stream(vbg):
            raise ValueError(f"Background video has no valid video stream: {vbg}")

    remotion_cli = get_remotion_cli()
    if not remotion_cli:
        raise RuntimeError(
            "Local Remotion CLI not found in remotion/node_modules. "
            "Run 'npm install' inside the remotion/ folder first."
        )
    cli_prefix, remotion_cwd = remotion_cli

    normalized_words = normalize_words(words)

    job_id = f"job_{uuid.uuid4().hex[:10]}"
    job_public_dir = JOB_PUBLIC_ROOT / job_id
    tmp_props_dir = create_job_dir("remotion")

    try:
        job_public_dir.mkdir(parents=True, exist_ok=True)

        # Stage mixed audio (original voice + optional ducked BGM/SFX)
        staged_audio = job_public_dir / f"audio{audio_path.suffix.lower() or '.wav'}"
        shutil.copy2(audio_path, staged_audio)

        video_rel: str | None = None
        if video_bg_path and Path(video_bg_path).is_file():
            vbg = Path(video_bg_path)
            staged_vid = job_public_dir / f"bg{vbg.suffix.lower() or '.mp4'}"
            shutil.copy2(vbg, staged_vid)
            video_rel = f"_job/{job_id}/{staged_vid.name}"

        avatar_rel: str | None = None
        if avatar_dir and Path(avatar_dir).is_dir() and lip_sync_data:
            av_src = Path(avatar_dir)
            dest_av = job_public_dir / "avatar"
            dest_av.mkdir(parents=True, exist_ok=True)

            required_imgs = [
                p for p in av_src.iterdir()
                if p.is_file() and p.suffix.lower() == ".png"
                and (p.name.startswith("head_") or p.name.startswith("mouth_") or p.name == "eyes_closed.png")
            ]
            for img in required_imgs:
                shutil.copy2(img, dest_av / img.name)

            neutral = dest_av / "head_neutral.png"
            if not neutral.is_file():
                raise FileNotFoundError(f"Avatar folder must contain head_neutral.png: {av_src}")
            for emo in ("happy", "surprised", "serious"):
                tgt = dest_av / f"head_{emo}.png"
                if not tgt.is_file():
                    shutil.copy2(neutral, tgt)

            mouth_x = dest_av / "mouth_X.png"
            if not mouth_x.is_file():
                raise FileNotFoundError(f"Avatar folder must contain mouth_X.png: {av_src}")
            for shape in ("A", "B", "C", "D", "E", "F", "G", "H"):
                tgt = dest_av / f"mouth_{shape}.png"
                if not tgt.is_file():
                    shutil.copy2(mouth_x, tgt)

            has_eyes_closed = (dest_av / "eyes_closed.png").is_file()
            if lip_sync_data is not None:
                lip_sync_data = {**lip_sync_data, "hasEyesClosed": has_eyes_closed}

            avatar_rel = f"_job/{job_id}/avatar"

        props = {
            "title": title,
            "videoSrc": video_rel,
            "audioSrc": f"_job/{job_id}/{staged_audio.name}",
            "avatarFolder": avatar_rel,
            "avatarPack": Path(avatar_dir).name if avatar_dir else None,
            "lipSync": lip_sync_data if avatar_rel else None,
            "words": normalized_words,
            "showSafeZones": bool(show_safe_zones),
            "showProgressBar": bool(show_progress_bar),
            "accentColor": accent_color,
            "textColor": text_color,
            "fontFamily": _resolve_font_family(font_name),
            "fontSize": int(font_size),
            "captionAnimation": caption_animation,
            "wordsPerChunk": max(1, int(words_per_chunk)),
            "uppercase": bool(uppercase),
            "durationInSeconds": round(duration_s, 3),
        }

        props_file = tmp_props_dir / "remotion_props.json"
        props_file.write_text(json.dumps(props, indent=2, ensure_ascii=False), encoding="utf-8")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            *cli_prefix,
            "render",
            "Reel",
            str(output_path.resolve()),
            f"--props={props_file.resolve()}",
            "--codec=h264",
            "--pixel-format=yuv420p",
        ]
        try:
            res = subprocess.run(
                cmd,
                cwd=str(remotion_cwd),
                text=True,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
                timeout=900,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("Remotion render timed out after 900s.") from exc
        if res.returncode != 0:
            detail = (res.stderr or res.stdout or "").strip()
            raise RuntimeError(
                f"Remotion render failed (exit {res.returncode}):\n{detail[-2000:]}"
            )

        validate_output_video(output_path, require_instagram_spec=True)
        return output_path
    finally:
        shutil.rmtree(job_public_dir, ignore_errors=True)
        cleanup_job_dir(tmp_props_dir)


def main() -> None:
    parser = argparse.ArgumentParser(description="Render a 9:16 Reel with Remotion.")
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--transcript", type=Path, required=True)
    parser.add_argument("-o", "--output", type=Path, default=EXPORT_DIR / "remotion_reel.mp4")
    parser.add_argument("--video-bg", type=Path, default=None)
    parser.add_argument("--avatar-dir", type=Path, default=None)
    parser.add_argument("--lipsync", type=Path, default=None)
    parser.add_argument("--title", default="")
    parser.add_argument("--font", default="Arial Black")
    parser.add_argument("--font-size", type=int, default=74)
    parser.add_argument("--accent", default="#FFD400")
    parser.add_argument("--text-color", default="#FFFFFF")
    parser.add_argument("--animation", default="pop", choices=["pop", "bounce", "highlight", "fade"])
    args = parser.parse_args()

    words = json.loads(args.transcript.read_text(encoding="utf-8")).get("words", [])
    lip = json.loads(args.lipsync.read_text(encoding="utf-8")) if args.lipsync else None
    out = render_with_remotion(
        args.output,
        args.audio,
        words,
        title=args.title,
        video_bg_path=args.video_bg,
        avatar_dir=args.avatar_dir,
        lip_sync_data=lip,
        font_name=args.font,
        font_size=args.font_size,
        accent_color=args.accent,
        text_color=args.text_color,
        caption_animation=args.animation,
    )
    print(f"Rendered Remotion Reel -> {out}")


if __name__ == "__main__":
    main()
