"""Isolated RVC v2 inference worker — runs inside .venv_rvc (Python 3.10/3.11/3.12).

Never imported by the Python 3.14 main environment; invoked as a subprocess by scripts/voice_studio.py.
Supports GTX 1650 (4 GB VRAM) half-precision CUDA and automatic CPU fallback.
"""

from __future__ import annotations

import argparse
import gc
import json
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Run RVC v2 voice conversion in isolated venv.")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True, help="Path to RVC .pth model.")
    parser.add_argument("--index", type=Path, default=None, help="Optional .index file.")
    parser.add_argument("--pitch", type=int, default=10, help="Semitone shift (e.g. +10 for male->mature female).")
    parser.add_argument("--f0-method", default="rmvpe", choices=["rmvpe", "harvest", "pm", "crepe"])
    parser.add_argument("--index-rate", type=float, default=0.65)
    parser.add_argument("--filter-radius", type=int, default=3)
    parser.add_argument("--rms-mix-rate", type=float, default=0.25)
    parser.add_argument("--protect", type=float, default=0.33)
    parser.add_argument("--device", default="auto", choices=["auto", "cuda", "cpu"])
    args = parser.parse_args()

    try:
        import torch
        from rvc_python.infer import RVCInference
    except ImportError as exc:
        print(
            json.dumps({
                "ok": False,
                "error": f"RVC dependencies missing in isolated venv: {exc}. Run scripts/setup_rvc_env.bat.",
            }),
            file=sys.stderr,
        )
        return 2

    use_device = args.device
    if use_device == "auto":
        use_device = "cuda:0" if torch.cuda.is_available() else "cpu"
    elif use_device == "cuda":
        use_device = "cuda:0" if torch.cuda.is_available() else "cpu"

    rvc = None
    try:
        print(f"[rvc_worker] Loading RVC model on {use_device}...", flush=True)
        rvc = RVCInference(device=use_device)
        rvc.load_model(str(args.model), version="v2", index_path=str(args.index) if args.index else "")
        rvc.set_params(
            f0method=args.f0_method,
            f0up_key=int(args.pitch),
            index_rate=float(args.index_rate),
            filter_radius=int(args.filter_radius),
            rms_mix_rate=float(args.rms_mix_rate),
            protect=float(args.protect),
        )
        print(f"[rvc_worker] Converting {args.input.name}...", flush=True)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        rvc.infer_file(str(args.input), str(args.output))

        if not args.output.is_file() or args.output.stat().st_size < 256:
            raise RuntimeError("RVC inference produced an empty output file.")

        print(json.dumps({"ok": True, "device": use_device, "output": str(args.output)}), flush=True)
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        return 1
    finally:
        if rvc is not None:
            del rvc
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()


if __name__ == "__main__":
    raise SystemExit(main())
