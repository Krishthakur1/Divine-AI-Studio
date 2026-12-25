"""Shared utilities for FFmpeg/FFprobe/Rhubarb discovery, disk safety, and style loading."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = PROJECT_ROOT / "Raw"
STYLE_DIR = PROJECT_ROOT / "Style"
FONTS_DIR = STYLE_DIR / "fonts"
EXPORT_DIR = PROJECT_ROOT / "Export"
WORK_DIR = PROJECT_ROOT / "work"
ASSETS_DIR = PROJECT_ROOT / "assets"
AVATARS_DIR = ASSETS_DIR / "avatars"
BROLL_DIR = ASSETS_DIR / "broll"
MUSIC_DIR = ASSETS_DIR / "music"
SFX_DIR = ASSETS_DIR / "sfx"
TOOLS_DIR = PROJECT_ROOT / "tools"

AUDIO_EXTENSIONS = {".mp3", ".m4a", ".wav", ".ogg", ".opus", ".aac", ".flac", ".wma"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}


def configure_model_caches() -> Path:
    """Point Hugging Face / Whisper model caches to D:\\hf_cache when available to protect C:."""
    default_cache = Path(r"D:\hf_cache") if Path("D:\\").exists() else (WORK_DIR / "hf_cache")
    if not os.environ.get("HF_HOME"):
        try:
            default_cache.mkdir(parents=True, exist_ok=True)
            os.environ["HF_HOME"] = str(default_cache)
            hub_cache = str(default_cache / "hub")
            os.environ.setdefault("HF_HUB_CACHE", hub_cache)
            os.environ.setdefault("HUGGINGFACE_HUB_CACHE", hub_cache)
            os.environ.setdefault("TORCH_HOME", str(default_cache / "torch"))
        except OSError:
            pass
    return Path(os.environ.get("HF_HOME", str(default_cache)))


# Configure cache immediately upon import (before faster_whisper/huggingface_hub load).
configure_model_caches()


def _find_binary(name: str) -> str:
    """Find ffmpeg/ffprobe on PATH or in standard Windows install folders."""
    found = shutil.which(name)
    if found:
        return found

    exe = f"{name}.exe" if os.name == "nt" and not name.endswith(".exe") else name
    candidates: list[Path] = []

    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            winget_root = Path(local_app) / "Microsoft" / "WinGet"
            candidates.append(winget_root / "Links" / exe)
            pkg_root = winget_root / "Packages"
            if pkg_root.exists():
                candidates.extend(pkg_root.glob(f"Gyan.FFmpeg*/*/bin/{exe}"))
                candidates.extend(pkg_root.glob(f"*ffmpeg*/**/bin/{exe}"))
        candidates.extend([
            Path(r"C:\ffmpeg\bin") / exe,
            Path(r"C:\Program Files\ffmpeg\bin") / exe,
            Path(r"C:\ProgramData\chocolatey\bin") / exe,
        ])

    for path in candidates:
        if path.is_file():
            return str(path)

    raise FileNotFoundError(
        f"Could not locate '{name}'. Install FFmpeg (e.g. winget install Gyan.FFmpeg) "
        "and restart your terminal."
    )


def get_ffmpeg() -> str:
    return _find_binary("ffmpeg")


def get_ffprobe() -> str:
    return _find_binary("ffprobe")


def get_rhubarb() -> str | None:
    """Locate Rhubarb Lip Sync CLI executable if installed under tools/rhubarb/ or PATH."""
    found = shutil.which("rhubarb")
    if found:
        return found
    rhubarb_root = TOOLS_DIR / "rhubarb"
    if rhubarb_root.exists():
        for exe in rhubarb_root.rglob("rhubarb.exe"):
            if exe.is_file():
                return str(exe)
    return None


def check_disk_space(min_free_gb: float = 0.8, target: Path | None = None) -> tuple[bool, str]:
    """Return (is_ok, message) for free space on the target drive."""
    path = (target or WORK_DIR).resolve()
    drive = Path(path.anchor) if path.anchor else path
    try:
        _, _, free = shutil.disk_usage(drive)
        free_gb = free / (1024 ** 3)
        if free_gb < min_free_gb:
            return (
                False,
                f"Low disk space on {drive} ({free_gb:.2f} GB free). "
                f"Free up space or clean work/ before rendering.",
            )
        return True, f"{drive} has {free_gb:.1f} GB free."
    except OSError as exc:
        return True, f"Could not check disk space: {exc}"


def ensure_not_raw_overwrite(output_path: Path) -> None:
    """Safety guard: refuse to write output files inside Raw/."""
    try:
        output_path.resolve().relative_to(RAW_DIR.resolve())
        raise ValueError(
            f"Safety block: refusing to write into Raw/ ({output_path}). "
            "Original files in Raw/ are strictly read-only."
        )
    except ValueError as exc:
        if "Safety block" in str(exc):
            raise


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def load_style(style_path: str | Path | None = None) -> dict[str, Any]:
    path = Path(style_path) if style_path else STYLE_DIR / "reel_style.json"
    return load_json(path)


def load_export_preset(name: str | None = None) -> dict[str, Any]:
    data = load_json(STYLE_DIR / "export_presets.json")
    preset_name = name or data["default"]
    if preset_name not in data["presets"]:
        available = ", ".join(sorted(data["presets"]))
        raise ValueError(f"Unknown preset '{preset_name}'. Available: {available}")
    return data["presets"][preset_name]


def escape_ffmpeg_filter_path(path: Path) -> str:
    """Escape a Windows or POSIX file path for use inside an FFmpeg filter argument."""
    posix = path.resolve().as_posix()
    return posix.replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


def ensure_work_dir(subdir: str | None = None) -> Path:
    target = WORK_DIR / subdir if subdir else WORK_DIR
    target.mkdir(parents=True, exist_ok=True)
    return target


def run_cmd(
    cmd: list[str],
    capture: bool = False,
    timeout: int | None = None,
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            cmd,
            check=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=capture,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"Command timed out after {timeout}s: {' '.join(cmd[:4])}"
        ) from exc


def probe_media(media_path: Path) -> dict[str, Any]:
    if not Path(media_path).is_file():
        raise FileNotFoundError(f"Media file not found: {media_path}")
    cmd = [
        get_ffprobe(),
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(media_path),
    ]
    res = run_cmd(cmd, capture=True, timeout=60)
    return json.loads(res.stdout)


def get_duration(media_path: Path) -> float:
    info = probe_media(media_path)
    return float(info.get("format", {}).get("duration", 0.0))


def has_audio_stream(media_path: Path) -> bool:
    info = probe_media(media_path)
    return any(s.get("codec_type") == "audio" for s in info.get("streams", []))


def has_video_stream(media_path: Path) -> bool:
    info = probe_media(media_path)
    # Ignore attached cover-art thumbnails on MP3/M4A files
    return any(
        s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic", 0)
        for s in info.get("streams", [])
    )


def is_audio_only(media_path: Path) -> bool:
    if media_path.suffix.lower() in AUDIO_EXTENSIONS:
        return True
    return has_audio_stream(media_path) and not has_video_stream(media_path)


def list_fonts() -> list[str]:
    """List custom font files in Style/fonts/ plus reliable Windows built-in fonts."""
    builtins = ["Arial Black", "Impact", "Segoe UI Black", "Trebuchet MS", "Arial"]
    custom: list[str] = []
    if FONTS_DIR.exists():
        for f in sorted(FONTS_DIR.iterdir()):
            if f.suffix.lower() in {".ttf", ".otf"}:
                custom.append(f.stem)
    return custom + builtins


def build_encode_args(preset: dict[str, Any], include_audio: bool = True) -> list[str]:
    args = [
        "-c:v",
        preset["video_codec"],
        "-preset",
        str(preset["preset"]),
        "-pix_fmt",
        preset.get("pixel_format", "yuv420p"),
    ]
    if "crf" in preset:
        args += ["-crf", str(preset["crf"])]
    if "cq" in preset:
        args += ["-cq", str(preset["cq"])]
    if include_audio:
        args += [
            "-c:a",
            preset.get("audio_codec", "aac"),
            "-b:a",
            preset.get("audio_bitrate", "192k"),
            "-ar",
            str(preset.get("audio_rate", 48000)),
        ]
    args += list(preset.get("extra_args", []))
    return args


def create_job_dir(prefix: str = "job") -> Path:
    """Create an isolated temporary directory under work/jobs/<prefix>_<id>."""
    safe_prefix = "".join(c if c.isalnum() or c in "-_" else "_" for c in prefix).strip("_") or "job"
    jobs_root = ensure_work_dir("jobs")
    job_dir = jobs_root / f"{safe_prefix}_{uuid.uuid4().hex[:10]}"
    job_dir.mkdir(parents=True, exist_ok=True)
    return job_dir


def cleanup_job_dir(job_dir: Path | None) -> None:
    """Remove only the specified job directory inside work/jobs/; never delete work/ itself."""
    if not job_dir:
        return
    try:
        jobs_root = (WORK_DIR / "jobs").resolve()
        target = Path(job_dir).resolve()
        target.relative_to(jobs_root)
        if target != jobs_root and target.exists():
            shutil.rmtree(target, ignore_errors=True)
    except ValueError:
        pass


def cleanup_stale_jobs(prefix: str = "ui_prep_", max_age_hours: float = 24.0) -> int:
    """Remove old temporary job folders matching prefix in work/jobs/."""
    import time

    jobs_root = WORK_DIR / "jobs"
    if not jobs_root.is_dir():
        return 0
    cutoff = time.time() - max(0.1, float(max_age_hours)) * 3600.0
    removed = 0
    for child in jobs_root.iterdir():
        if not child.is_dir() or not child.name.startswith(prefix):
            continue
        try:
            if child.stat().st_mtime < cutoff:
                shutil.rmtree(child, ignore_errors=True)
                removed += 1
        except OSError:
            pass
    return removed


def validate_audio_file(audio_path: Path, min_bytes: int = 256) -> dict[str, Any]:
    """Verify that an audio file exists, is non-empty, and has a valid audio stream."""
    path = Path(audio_path)
    if not path.is_file():
        raise RuntimeError(f"Audio file was not created: {path}")
    size = path.stat().st_size
    if size < min_bytes:
        raise RuntimeError(f"Audio file is too small or empty ({size} bytes): {path}")
    info = probe_media(path)
    duration = float(info.get("format", {}).get("duration", 0.0))
    if duration <= 0:
        raise RuntimeError(f"Audio file has invalid duration ({duration}s): {path}")
    if not has_audio_stream(path):
        raise RuntimeError(f"File contains no valid audio stream: {path}")
    return info


def validate_output_video(
    output_path: Path,
    min_bytes: int = 1024,
    require_instagram_spec: bool = False,
) -> dict[str, Any]:
    """Verify that a rendered MP4 exists, is non-empty, and meets video/Instagram specs."""
    path = Path(output_path)
    if not path.is_file():
        raise RuntimeError(f"Output video was not created: {path}")
    size = path.stat().st_size
    if size < min_bytes:
        raise RuntimeError(f"Output video is too small or empty ({size} bytes): {path}")
    info = probe_media(path)
    duration = float(info.get("format", {}).get("duration", 0.0))
    if duration <= 0:
        raise RuntimeError(f"Output video has invalid duration ({duration}s): {path}")
    if not has_video_stream(path):
        raise RuntimeError(f"Output file contains no video stream: {path}")

    if require_instagram_spec:
        streams = info.get("streams", [])
        v = next(
            (s for s in streams if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic", 0)),
            None,
        )
        if not v:
            raise RuntimeError(f"Output file missing video stream: {path}")
        w = int(v.get("width") or 0)
        h = int(v.get("height") or 0)
        if (w, h) != (1080, 1920):
            raise RuntimeError(f"Expected 1080x1920 vertical video, got {w}x{h}: {path}")
        if v.get("codec_name") != "h264":
            raise RuntimeError(f"Expected h264 video codec, got {v.get('codec_name')}: {path}")
        if v.get("pix_fmt") not in {"yuv420p", "yuvj420p"}:
            raise RuntimeError(f"Expected yuv420p pixel format, got {v.get('pix_fmt')}: {path}")
        a = next((s for s in streams if s.get("codec_type") == "audio"), None)
        if a and a.get("codec_name") != "aac":
            raise RuntimeError(f"Expected aac audio codec, got {a.get('codec_name')}: {path}")
    return info


def get_remotion_cli() -> tuple[list[str], Path] | None:
    """Return (command_prefix, remotion_dir) for local Remotion CLI if installed."""
    remotion_dir = PROJECT_ROOT / "remotion"
    local_js = remotion_dir / "node_modules" / "@remotion" / "cli" / "remotion-cli.js"
    node_bin = shutil.which("node")
    if local_js.is_file() and node_bin:
        return [node_bin, str(local_js)], remotion_dir
    local_cmd = remotion_dir / "node_modules" / ".bin" / ("remotion.cmd" if os.name == "nt" else "remotion")
    if local_cmd.is_file():
        return [str(local_cmd)], remotion_dir
    return None


def check_dependencies() -> dict[str, Any]:
    """Inspect external tools and Python packages without downloading models or modifying files."""
    report: dict[str, Any] = {
        "ffmpeg": {"ok": False, "detail": "Not found"},
        "ffprobe": {"ok": False, "detail": "Not found"},
        "rhubarb": {"ok": False, "detail": "Not found (RMS audio-energy fallback active)"},
        "node": {"ok": False, "detail": "Not found"},
        "remotion": {"ok": False, "detail": "Local Remotion CLI not found in remotion/node_modules"},
        "faster_whisper": {"ok": False, "detail": "Not installed"},
        "ctranslate2": {"ok": False, "detail": "Not installed"},
        "gradio": {"ok": False, "detail": "Not installed"},
        "numpy": {"ok": False, "detail": "Not installed"},
        "onnxruntime": {"ok": False, "detail": "Not installed"},
        "disk": {"ok": True, "detail": ""},
        "hf_cache": str(configure_model_caches()),
    }

    for key, fn in (("ffmpeg", get_ffmpeg), ("ffprobe", get_ffprobe)):
        try:
            report[key] = {"ok": True, "detail": fn()}
        except FileNotFoundError as exc:
            report[key] = {"ok": False, "detail": str(exc)}

    rhubarb = get_rhubarb()
    if rhubarb:
        report["rhubarb"] = {"ok": True, "detail": rhubarb}

    node_bin = shutil.which("node")
    if node_bin:
        try:
            res = subprocess.run([node_bin, "--version"], capture_output=True, text=True, timeout=5)
            ver = res.stdout.strip() or node_bin
            report["node"] = {"ok": res.returncode == 0, "detail": ver}
        except Exception as exc:
            report["node"] = {"ok": False, "detail": str(exc)}

    rem_cli = get_remotion_cli()
    if rem_cli:
        report["remotion"] = {"ok": True, "detail": f"Local CLI ready ({rem_cli[0][0]})"}

    for pkg in ("faster_whisper", "gradio", "numpy", "onnxruntime"):
        try:
            mod = __import__(pkg)
            ver = getattr(mod, "__version__", "installed")
            report[pkg] = {"ok": True, "detail": str(ver)}
        except Exception as exc:
            report[pkg] = {"ok": False, "detail": str(exc)}

    try:
        import ctranslate2
        cuda_cnt = 0
        try:
            cuda_cnt = ctranslate2.get_cuda_device_count()
        except Exception:
            cuda_cnt = 0
        cuda_note = f"CUDA devices: {cuda_cnt}" if cuda_cnt > 0 else "CPU int8 mode"
        report["ctranslate2"] = {"ok": True, "detail": f"{ctranslate2.__version__} ({cuda_note})"}
    except Exception as exc:
        report["ctranslate2"] = {"ok": False, "detail": str(exc)}

    disk_ok, disk_msg = check_disk_space(min_free_gb=0.6, target=WORK_DIR)
    report["disk"] = {"ok": disk_ok, "detail": disk_msg}
    return report
