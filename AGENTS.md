# Workspace Guide — Reel Project

This is a local 9:16 vertical video editing workspace on Windows.

## Environment & Conventions

- **Python**: Always use the project virtualenv `.\.venv\Scripts\python.exe` and `.\.venv\Scripts\pip.exe`. Never install packages globally. Update `requirements.txt` after adding packages (`.\.venv\Scripts\pip.exe freeze > requirements.txt`).
- **FFmpeg / FFprobe**: Installed via WinGet (`Gyan.FFmpeg`). `scripts/media_utils.py` locates them automatically even if a shell hasn't reloaded `PATH`.
- **Folders**:
  - `Raw/` — Read-only source footage unless the user asks otherwise. Never overwrite originals.
  - `work/` — Scratch/intermediate outputs (trimmed clips, WAVs, `.transcript.json`, `.srt`, `.ass`, `.edl.json`).
  - `Style/` — Reusable presets (`reel_style.json`, `export_presets.json`), LUTs, fonts.
  - `Export/` — Final rendered deliverables.
  - `remotion/` — Remotion v4 React studio (`npm run studio`, `npm run render`, `npm run typecheck`).
- **Hardware**: NVIDIA GeForce GTX 1650 (4 GB VRAM). `reel_nvenc` uses `h264_nvenc` for fast encoding; `transcribe.py` automatically falls back to CPU `int8` if CUDA/cuDNN isn't configured for `ctranslate2`.
- **Default Reel Spec**: 1080×1920 (9:16), 30 fps, H.264 `yuv420p`, AAC 48 kHz 192 kbps, `-14 LUFS` integrated loudness, safe margins top 220px / bottom 340px / left 60px / right 140px.
