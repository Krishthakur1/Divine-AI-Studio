"""Modular backend services for Divine AI Studio:
- Persistent Project Management (work/projects/)
- Real Render Job Queue with progress, logs, retry & cancellation
- Real FFmpeg Timeline Editing (trim, split, join, color/visual adjustments)
- Modular AI Video Generation Providers (local FFmpeg/Remotion + cloud status checks)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from media_utils import (
    ASSETS_DIR,
    EXPORT_DIR,
    PROJECT_ROOT,
    WORK_DIR,
    ensure_not_raw_overwrite,
    get_duration,
    get_ffmpeg,
    has_video_stream,
    run_cmd,
    validate_output_video,
)

PROJECTS_DIR = WORK_DIR / "projects"
PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
QUEUE_FILE = WORK_DIR / "render_queue.json"

EXPORT_FORMATS: dict[str, dict[str, Any]] = {
    "instagram_reels": {"label": "Instagram Reels (1080×1920 · 30 FPS)", "width": 1080, "height": 1920, "fps": 30},
    "youtube_shorts": {"label": "YouTube Shorts (1080×1920 · 30 FPS)", "width": 1080, "height": 1920, "fps": 30},
    "youtube_landscape": {"label": "YouTube Landscape (1920×1080 · 30 FPS)", "width": 1920, "height": 1080, "fps": 30},
    "square": {"label": "Square (1080×1080 · 30 FPS)", "width": 1080, "height": 1080, "fps": 30},
    "custom": {"label": "Custom Resolution & FPS", "width": 1080, "height": 1920, "fps": 30},
}

_QUEUE_LOCK = threading.Lock()
_ENCODER_CACHE: dict[str, bool] | None = None


def detect_ffmpeg_encoders() -> dict[str, bool]:
    """Probe available FFmpeg H.264 encoders (NVENC vs libx264)."""
    global _ENCODER_CACHE
    if _ENCODER_CACHE is not None:
        return _ENCODER_CACHE
    nvenc = False
    x264 = False
    try:
        res = subprocess.run(
            [get_ffmpeg(), "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        txt = res.stdout or ""
        nvenc = "h264_nvenc" in txt
        x264 = "libx264" in txt
    except Exception:
        pass
    _ENCODER_CACHE = {"h264_nvenc": nvenc, "libx264": x264}
    return _ENCODER_CACHE


# ---------------------------------------------------------------------------
# Project Persistence
# ---------------------------------------------------------------------------

def _safe_project_id(project_id: str) -> str:
    clean = "".join(c for c in (project_id or "") if c.isalnum() or c in "-_")
    if not clean:
        raise ValueError("Invalid project ID.")
    return clean


def list_projects() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if not PROJECTS_DIR.exists():
        return items
    for pdir in PROJECTS_DIR.iterdir():
        meta_file = pdir / "project.json"
        if pdir.is_dir() and meta_file.is_file():
            try:
                items.append(json.loads(meta_file.read_text(encoding="utf-8")))
            except Exception:
                continue
    items.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
    return items


def create_project(
    name: str,
    category: str = "Spiritual & Devotional",
    aspect_preset: str = "instagram_reels",
) -> dict[str, Any]:
    clean_name = (name or "Untitled Divine Project").strip()[:80]
    pid = f"proj_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    pdir = PROJECTS_DIR / pid
    pdir.mkdir(parents=True, exist_ok=True)
    now = datetime.now().isoformat(timespec="seconds")
    data: dict[str, Any] = {
        "id": pid,
        "name": clean_name,
        "category": category,
        "aspect_preset": aspect_preset,
        "created_at": now,
        "updated_at": now,
        "prepared_media_path": "",
        "prepared_media_url": "",
        "is_audio_only": False,
        "duration_s": 0.0,
        "avatar_pack": "devi",
        "mode": "2D Anime Avatar (Local Lip-Sync)",
        "hook_title": "",
        "subtitles_text": "",
        "transcript_json": "[]",
        "timeline_clips": [],
        "exports": [],
    }
    (pdir / "project.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return data


def get_project(project_id: str) -> dict[str, Any]:
    pid = _safe_project_id(project_id)
    meta_file = PROJECTS_DIR / pid / "project.json"
    if not meta_file.is_file():
        raise FileNotFoundError(f"Project '{pid}' not found.")
    return json.loads(meta_file.read_text(encoding="utf-8"))


def save_project(project_id: str, updates: dict[str, Any]) -> dict[str, Any]:
    pid = _safe_project_id(project_id)
    current = get_project(pid)
    allowed = {
        "name", "category", "aspect_preset", "prepared_media_path",
        "prepared_media_url", "is_audio_only", "duration_s", "avatar_pack",
        "mode", "hook_title", "subtitles_text", "transcript_json",
        "timeline_clips", "exports",
    }
    for k, v in updates.items():
        if k in allowed:
            current[k] = v
    current["updated_at"] = datetime.now().isoformat(timespec="seconds")
    (PROJECTS_DIR / pid / "project.json").write_text(
        json.dumps(current, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return current


def rename_project(project_id: str, new_name: str) -> dict[str, Any]:
    clean = (new_name or "").strip()[:80]
    if not clean:
        raise ValueError("Project name cannot be empty.")
    return save_project(project_id, {"name": clean})


# ---------------------------------------------------------------------------
# Render Job Queue (Real Persistence + Progress)
# ---------------------------------------------------------------------------

def _read_queue() -> list[dict[str, Any]]:
    if not QUEUE_FILE.is_file():
        return []
    try:
        data = json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _write_queue(jobs: list[dict[str, Any]]) -> None:
    QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True)
    QUEUE_FILE.write_text(json.dumps(jobs[-40:], indent=2, ensure_ascii=False), encoding="utf-8")


def list_render_jobs() -> list[dict[str, Any]]:
    with _QUEUE_LOCK:
        jobs = _read_queue()
        return list(reversed(jobs))


def create_render_job(title: str, format_key: str, engine: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    job = {
        "id": f"job_{uuid.uuid4().hex[:8]}",
        "title": (title or "Divine Reel").strip()[:60],
        "format": format_key,
        "engine": engine,
        "status": "queued",
        "progress": 0,
        "stage": "Queued",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "output_url": None,
        "filename": None,
        "error": None,
        "logs": [],
        "params": params or {},
        "cancel_requested": False,
    }
    with _QUEUE_LOCK:
        jobs = _read_queue()
        jobs.append(job)
        _write_queue(jobs)
    return job


def update_render_job(job_id: str, **fields: Any) -> dict[str, Any] | None:
    with _QUEUE_LOCK:
        jobs = _read_queue()
        for job in jobs:
            if job["id"] == job_id:
                for k, v in fields.items():
                    if k == "append_log":
                        job.setdefault("logs", []).append(str(v))
                    else:
                        job[k] = v
                job["updated_at"] = datetime.now().isoformat(timespec="seconds")
                _write_queue(jobs)
                return job
    return None


def get_render_job(job_id: str) -> dict[str, Any] | None:
    with _QUEUE_LOCK:
        for job in _read_queue():
            if job["id"] == job_id:
                return job
    return None


def cancel_render_job(job_id: str) -> dict[str, Any] | None:
    return update_render_job(job_id, cancel_requested=True, status="cancelled", stage="Cancelled by user")


# ---------------------------------------------------------------------------
# Real FFmpeg Timeline Editing Operations
# ---------------------------------------------------------------------------

def timeline_trim_clip(src_path: Path, start_s: float, end_s: float, out_path: Path) -> dict[str, Any]:
    src = Path(src_path)
    out = Path(out_path)
    ensure_not_raw_overwrite(out)
    if not src.is_file():
        raise FileNotFoundError(f"Source clip not found: {src}")
    dur = get_duration(src)
    s = max(0.0, float(start_s))
    e = min(dur, float(end_s)) if float(end_s) > 0 else dur
    if e <= s + 0.05:
        raise ValueError(f"Invalid trim range: {s:.2f}s to {e:.2f}s (duration {dur:.2f}s).")
    out.parent.mkdir(parents=True, exist_ok=True)
    run_cmd([
        get_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{s:.3f}", "-to", f"{e:.3f}", "-i", str(src),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", str(out),
    ], timeout=180)
    return {"output": str(out), "duration_s": round(get_duration(out), 2)}


def timeline_split_clip(src_path: Path, split_s: float, out_dir: Path) -> dict[str, Any]:
    src = Path(src_path)
    if not src.is_file():
        raise FileNotFoundError(f"Source clip not found: {src}")
    dur = get_duration(src)
    t = float(split_s)
    if t <= 0.1 or t >= dur - 0.1:
        raise ValueError(f"Split point {t:.2f}s must be strictly between 0.1s and {dur - 0.1:.2f}s.")
    out_dir.mkdir(parents=True, exist_ok=True)
    part1 = out_dir / f"{src.stem}_part1.mp4"
    part2 = out_dir / f"{src.stem}_part2.mp4"
    r1 = timeline_trim_clip(src, 0.0, t, part1)
    r2 = timeline_trim_clip(src, t, dur, part2)
    return {"part1": r1, "part2": r2}


def timeline_join_clips(clip_paths: list[Path], out_path: Path) -> dict[str, Any]:
    if len(clip_paths) < 2:
        raise ValueError("Select at least 2 clips to join.")
    out = Path(out_path)
    ensure_not_raw_overwrite(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    norm_clips: list[Path] = []
    for idx, cp in enumerate(clip_paths):
        if not cp.is_file() or not has_video_stream(cp):
            raise ValueError(f"Invalid video clip: {cp.name}")
        norm = out.parent / f"_join_norm_{idx}.mp4"
        run_cmd([
            get_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(cp),
            "-vf", "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,fps=30",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", str(norm),
        ], timeout=180)
        norm_clips.append(norm)

    concat_txt = out.parent / "_join_list.txt"
    concat_txt.write_text(
        "\n".join(f"file '{p.resolve().as_posix()}'" for p in norm_clips),
        encoding="utf-8",
    )
    run_cmd([
        get_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(concat_txt),
        "-c", "copy", str(out),
    ], timeout=180)
    return {"output": str(out), "duration_s": round(get_duration(out), 2)}


def timeline_apply_adjustments(
    src_path: Path,
    out_path: Path,
    brightness: float = 0.0,
    contrast: float = 1.0,
    saturation: float = 1.0,
) -> dict[str, Any]:
    src = Path(src_path)
    out = Path(out_path)
    ensure_not_raw_overwrite(out)
    if not src.is_file():
        raise FileNotFoundError(f"Source clip not found: {src}")
    out.parent.mkdir(parents=True, exist_ok=True)
    eq = f"eq=brightness={float(brightness):.2f}:contrast={float(contrast):.2f}:saturation={float(saturation):.2f}"
    run_cmd([
        get_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src), "-vf", eq,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "copy", str(out),
    ], timeout=180)
    return {"output": str(out), "duration_s": round(get_duration(out), 2)}


# ---------------------------------------------------------------------------
# Modular AI Video Generation Providers
# ---------------------------------------------------------------------------

def get_ai_providers_status() -> list[dict[str, Any]]:
    return [
        {
            "id": "local_ffmpeg_motion",
            "name": "Local FFmpeg Motion Engine (Ken Burns + Color)",
            "type": "local",
            "available": True,
            "detail": "Ready locally (Image-to-Video & Text-to-Video)",
        },
        {
            "id": "local_devi_narrator",
            "name": "Local Devi Narrator (edge-tts + Remotion/FFmpeg)",
            "type": "local",
            "available": True,
            "detail": "Ready locally (Hindi/Hinglish Text-to-Video)",
        },
        {
            "id": "cloud_runway",
            "name": "Runway Gen-3 Alpha (Cloud API)",
            "type": "cloud",
            "available": bool(os.environ.get("RUNWAY_API_KEY", "").strip()),
            "detail": "Configured" if os.environ.get("RUNWAY_API_KEY", "").strip() else "Requires RUNWAY_API_KEY in .env",
        },
        {
            "id": "cloud_kling",
            "name": "Kling AI Video (Cloud API)",
            "type": "cloud",
            "available": bool(os.environ.get("KLING_API_KEY", "").strip()),
            "detail": "Configured" if os.environ.get("KLING_API_KEY", "").strip() else "Requires KLING_API_KEY in .env",
        },
    ]


def generate_image_to_video(
    image_path: Path,
    output_path: Path,
    motion_style: str = "zoom_in",
    duration_s: float = 5.0,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
) -> dict[str, Any]:
    """Generate a real animated MP4 from a still image using FFmpeg zoompan."""
    img = Path(image_path)
    out = Path(output_path)
    ensure_not_raw_overwrite(out)
    if not img.is_file():
        raise FileNotFoundError(f"Image not found: {img}")
    dur = max(2.0, min(30.0, float(duration_s)))
    frames = int(round(dur * fps))
    out.parent.mkdir(parents=True, exist_ok=True)

    if motion_style == "zoom_out":
        zp = f"zoompan=z='if(lte(zoom,1.0),1.18,max(1.0,zoom-0.0012))':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={width}x{height}:fps={fps}"
    elif motion_style == "pan_right":
        zp = f"zoompan=z='1.12':d={frames}:x='min(iw-iw/zoom, on*1.2)':y='ih/2-(ih/zoom/2)':s={width}x{height}:fps={fps}"
    elif motion_style == "pan_left":
        zp = f"zoompan=z='1.12':d={frames}:x='max(0, (iw-iw/zoom)-on*1.2)':y='ih/2-(ih/zoom/2)':s={width}x{height}:fps={fps}"
    else:
        zp = f"zoompan=z='min(zoom+0.0012,1.18)':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={width}x{height}:fps={fps}"

    vf = f"scale=2160:-2:flags=lanczos,{zp},format=yuv420p"
    run_cmd([
        get_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        "-loop", "1", "-i", str(img),
        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
        "-vf", vf, "-t", f"{dur:.2f}",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
        str(out),
    ], timeout=180)
    validate_output_video(out, require_instagram_spec=False)
    return {"output": str(out), "duration_s": round(get_duration(out), 2)}


def generate_text_to_video_local(
    prompt_text: str,
    output_path: Path,
    preset: str = "devi",
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
) -> dict[str, Any]:
    """Generate a real narrated Devi/spiritual video from text using edge-tts + Devi visual + FFmpeg."""
    from tts_voice import generate_spiritual_tts

    out = Path(output_path)
    ensure_not_raw_overwrite(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp_wav = out.with_suffix(".tts.wav")
    try:
        tts_rep = generate_spiritual_tts(prompt_text, tmp_wav, preset=preset)
        dur = max(2.0, float(tts_rep["duration_s"]))
        devi_img = ASSETS_DIR / "avatars" / "devi" / "head_happy.png"
        if not devi_img.is_file():
            devi_img = ASSETS_DIR / "avatars" / "aria_cyber" / "head_happy.png"

        if devi_img.is_file():
            frames = int(round(dur * fps))
            vf = (
                f"scale=2160:-2:flags=lanczos,"
                f"zoompan=z='min(zoom+0.0008,1.12)':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={width}x{height}:fps={fps},"
                f"format=yuv420p"
            )
            run_cmd([
                get_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
                "-loop", "1", "-i", str(devi_img), "-i", str(tmp_wav),
                "-vf", vf, "-t", f"{dur:.2f}",
                "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
                str(out),
            ], timeout=240)
        else:
            run_cmd([
                get_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", f"color=c=#15130F:s={width}x{height}:r={fps}",
                "-i", str(tmp_wav), "-t", f"{dur:.2f}",
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart",
                str(out),
            ], timeout=180)
        validate_output_video(out, require_instagram_spec=False)
        return {"output": str(out), "duration_s": round(dur, 2), "preset": tts_rep["preset"]}
    finally:
        tmp_wav.unlink(missing_ok=True)
