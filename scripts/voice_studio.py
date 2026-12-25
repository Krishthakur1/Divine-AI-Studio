"""AI Voice Studio backend: manages isolated RVC v2 environment, model imports, and voice conversion."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from media_utils import (
    ASSETS_DIR,
    EXPORT_DIR,
    PROJECT_ROOT,
    ensure_not_raw_overwrite,
    get_duration,
    get_ffmpeg,
    has_audio_stream,
    run_cmd,
    validate_audio_file,
)

VOICE_MODELS_DIR = ASSETS_DIR / "voice_models"
VOICE_EXPORT_DIR = EXPORT_DIR / "voice_studio"
RVC_VENV_PYTHON = PROJECT_ROOT / ".venv_rvc" / "Scripts" / "python.exe"
RVC_WORKER_SCRIPT = PROJECT_ROOT / "scripts" / "rvc_worker.py"


def get_rvc_python() -> Path | None:
    """Return path to isolated Python 3.10-3.12 interpreter for RVC if available."""
    override = os.environ.get("VOICE_CONVERSION_PYTHON", "").strip()
    if override and Path(override).is_file():
        return Path(override)
    if RVC_VENV_PYTHON.is_file():
        return RVC_VENV_PYTHON
    return None


def list_voice_models() -> list[dict[str, Any]]:
    """Discover installed RVC v2 voice models in assets/voice_models/<name>/."""
    if not VOICE_MODELS_DIR.is_dir():
        return []
    models: list[dict[str, Any]] = []
    for folder in sorted(VOICE_MODELS_DIR.iterdir()):
        if not folder.is_dir():
            continue
        pth_files = sorted(folder.glob("*.pth"))
        if not pth_files:
            continue
        index_files = sorted(folder.glob("*.index"))
        meta_path = folder / "meta.json"
        meta: dict[str, Any] = {}
        if meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        models.append({
            "id": folder.name,
            "display_name": meta.get("display_name") or folder.name,
            "pth": str(pth_files[0]),
            "index": str(index_files[0]) if index_files else None,
            "license": meta.get("license", "User-imported"),
            "default_pitch": int(meta.get("default_pitch", 10)),
        })
    return models


def get_voice_studio_status() -> dict[str, Any]:
    """Inspect isolated RVC environment and installed models without fabricating availability."""
    py_path = get_rvc_python()
    env_ready = False
    env_detail = "Not installed (.venv_rvc missing). Run scripts/setup_rvc_env.bat."

    if py_path:
        try:
            res = subprocess.run(
                [str(py_path), "-c", "import torch, rvc_python; print('CUDA=' + str(torch.cuda.is_available()))"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if res.returncode == 0:
                env_ready = True
                env_detail = f"Ready ({py_path}, {res.stdout.strip()})"
            else:
                env_detail = f"Isolated Python found ({py_path}), but rvc_python/torch missing: {res.stderr.strip()[:200]}"
        except Exception as exc:
            env_detail = f"Error checking isolated Python ({py_path}): {exc}"

    models = list_voice_models()
    return {
        "env_ready": env_ready,
        "env_detail": env_detail,
        "models": models,
        "models_dir": str(VOICE_MODELS_DIR),
        "ready_for_conversion": env_ready and len(models) > 0,
    }


def import_voice_model(
    model_name: str,
    pth_path: str | Path,
    index_path: str | Path | None = None,
    license_note: str = "User-imported licensed RVC v2 model",
    default_pitch: int = 10,
) -> dict[str, Any]:
    """Import a user-provided RVC v2 .pth (and optional .index) into assets/voice_models/<name>/."""
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in (model_name or "").strip()).strip("_")
    if not safe_name:
        raise ValueError("Please enter a valid model name (letters, numbers, hyphens, underscores).")

    pth_src = Path(pth_path)
    if not pth_src.is_file() or pth_src.suffix.lower() != ".pth":
        raise ValueError("Model checkpoint must be a valid .pth file.")

    dest_dir = VOICE_MODELS_DIR / safe_name
    if dest_dir.exists() and any(dest_dir.glob("*.pth")):
        raise FileExistsError(f"Voice model '{safe_name}' already exists in {dest_dir}. Choose a different name.")

    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_pth = dest_dir / pth_src.name
    shutil.copy2(pth_src, dest_pth)

    dest_idx: Path | None = None
    if index_path:
        idx_src = Path(index_path)
        if not idx_src.is_file() or idx_src.suffix.lower() != ".index":
            shutil.rmtree(dest_dir, ignore_errors=True)
            raise ValueError("Optional index file must have a .index extension.")
        dest_idx = dest_dir / idx_src.name
        shutil.copy2(idx_src, dest_idx)

    meta = {
        "display_name": model_name.strip(),
        "license": license_note.strip() or "User-imported",
        "default_pitch": int(default_pitch),
    }
    (dest_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return {
        "id": safe_name,
        "display_name": meta["display_name"],
        "pth": str(dest_pth),
        "index": str(dest_idx) if dest_idx else None,
    }


def _extract_mono_wav(src: Path, dst_wav: Path) -> Path:
    dst_wav.parent.mkdir(parents=True, exist_ok=True)
    run_cmd([
        get_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src), "-vn", "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le",
        str(dst_wav),
    ], timeout=120)
    validate_audio_file(dst_wav)
    return dst_wav


def convert_voice(
    input_audio_path: Path,
    output_wav_path: Path,
    model_id: str,
    pitch_shift: int = 10,
    f0_method: str = "rmvpe",
    index_rate: float = 0.65,
    filter_radius: int = 3,
    rms_mix_rate: float = 0.25,
    protect: float = 0.33,
    device: str = "auto",
) -> dict[str, Any]:
    """Run genuine AI voice conversion via isolated RVC v2 subprocess worker."""
    src = Path(input_audio_path)
    out = Path(output_wav_path)
    ensure_not_raw_overwrite(out)
    if not src.is_file():
        raise FileNotFoundError(f"Input audio not found: {src}")
    if src.resolve() == out.resolve():
        raise ValueError("Safety block: converted output must not overwrite original audio.")
    if not has_audio_stream(src):
        raise ValueError(f"Input file has no audio stream: {src}")

    status = get_voice_studio_status()
    if not status["env_ready"]:
        raise RuntimeError(
            f"AI Voice Conversion environment is not ready: {status['env_detail']}\n"
            "See VOICE_STUDIO_SETUP.md and run scripts/setup_rvc_env.bat."
        )

    models = {m["id"]: m for m in status["models"]}
    if model_id not in models:
        raise ValueError(
            f"Voice model '{model_id}' not found in {VOICE_MODELS_DIR}. "
            "Import a licensed RVC v2 .pth model first."
        )
    model = models[model_id]
    rvc_py = get_rvc_python()
    assert rvc_py is not None

    prep_wav = out.parent / f"{out.stem}_input_48k.wav"
    _extract_mono_wav(src, prep_wav)

    cmd = [
        str(rvc_py),
        str(RVC_WORKER_SCRIPT),
        "--input", str(prep_wav),
        "--output", str(out),
        "--model", str(model["pth"]),
        "--pitch", str(int(pitch_shift)),
        "--f0-method", str(f0_method),
        "--index-rate", str(float(index_rate)),
        "--filter-radius", str(int(filter_radius)),
        "--rms-mix-rate", str(float(rms_mix_rate)),
        "--protect", str(float(protect)),
        "--device", str(device),
    ]
    if model.get("index"):
        cmd += ["--index", str(model["index"])]

    try:
        res = subprocess.run(
            cmd,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            timeout=600,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("AI voice conversion timed out after 600s.") from exc
    finally:
        prep_wav.unlink(missing_ok=True)

    if res.returncode != 0:
        err = (res.stderr or res.stdout or "").strip()
        raise RuntimeError(f"RVC conversion failed (exit {res.returncode}):\n{err[-1200:]}")

    validate_audio_file(out)
    return {
        "output": str(out),
        "duration_s": round(get_duration(out), 3),
        "model": model["display_name"],
        "pitch_shift": int(pitch_shift),
        "f0_method": f0_method,
        "logs": res.stdout.strip(),
    }
