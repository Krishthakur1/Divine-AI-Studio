# Divine AI Studio (`Divine-AI-Studio`)

A **Golden Glassmorphism** AI-powered Video Production Studio featuring a **Devi Welcome Experience**, **Spiritual Character Studio**, **AI Voice Studio** (Edge-TTS + RVC v2), **Text-to-Video**, **Image-to-Video**, **Faster-Whisper Hindi/Hinglish Captions**, **2D Layered Anime Lip-Sync**, **FFmpeg Timeline Editing**, and **Remotion / NVENC Multi-Format Rendering**.

---

## Architecture Overview

- **Backend (`app/server.py`, `scripts/studio_services.py`)**: FastAPI + Uvicorn serving the studio SPA and REST APIs for project persistence (`work/projects/`), background render job queue (`work/render_queue.json`), FFmpeg timeline operations, Whisper transcription, Edge-TTS, RVC v2 subprocesses, and Remotion rendering.
- **Frontend (`app/static/index.html`, `studio.css`, `studio.js`)**: Dual-theme (**Dark Golden** & **Light Champagne**) glassmorphic workspace with a Devi welcome landing page and 14 studio views.
- **Video Engines**:
  - **FFmpeg**: Silence trimming, B-roll composition, Ken Burns Image-to-Video, clip trim/split/color adjustments, audio mixing/auto-ducking, and `h264_nvenc` / `libx264` encoding.
  - **Remotion v4 (`remotion/`)**: Programmatic 9:16 composition (`ReelComposition.tsx`, `LayeredAvatar.tsx`, `CaptionsOverlay.tsx`).
  - **Rhubarb Lip Sync (`tools/rhubarb/`)**: Phoneme viseme cues with automatic RMS audio-energy fallback when Rhubarb is not present.

---

## Feature Status (Local vs. Online Cloud)

| Feature | Local Windows (GTX 1650) | Online Container (`Dockerfile`) | Notes |
|---|---|---|---|
| Devi Welcome & Golden Glass UI | Ready | Ready | Served by FastAPI |
| Project Persistence & Render Queue | Ready | Ready | Ephemeral unless volume-mounted |
| Spiritual Voice TTS (`edge-tts` Devi/Sage) | Ready | Ready | Uses Microsoft Edge Neural TTS |
| Text-to-Video & Image-to-Video (Local) | Ready | Ready | FFmpeg + Devi visual / `zoompan` |
| Whisper Transcription (Hindi/Hinglish) | Ready (`CUDA`/`int8`) | Ready (CPU `int8`) | Downloads model on first run |
| FFmpeg Timeline Trim / Color / Export | Ready (`h264_nvenc`) | Ready (`libx264`) | Auto-detects available encoders |
| 2D Anime Avatar Lip-Sync (Remotion) | Ready (Rhubarb) | Ready (RMS fallback) | Place `rhubarb` binary in `tools/rhubarb/` if needed |
| RVC v2 Voice Conversion | Requires `.venv_rvc` + `.pth` | GPU Server Recommended | See `VOICE_STUDIO_SETUP.md` |
| SadTalker / MuseTalk Portrait Video | Google Colab T4 | Google Colab T4 | See `notebooks/ai_lipsync_colab.ipynb` |
| Cloud T2V/I2V (Runway / Kling) | Requires API Key | Requires API Key | Set in `.env` |

---

## Local Setup (Windows)

### 1. Python Virtual Environment
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install edge-tts
```

### 2. External Tools
- **FFmpeg & FFprobe**: `winget install Gyan.FFmpeg`
- **Node.js & Remotion**:
  ```powershell
  cd remotion
  npm install
  cd ..
  ```
- **Rhubarb Lip Sync (Optional)**: Extract into `tools/rhubarb/` for phoneme-accurate 2D mouth cues.
- **RVC v2 (Optional)**: Install Python 3.11 and run `.\scripts\setup_rvc_env.bat`.

### 3. Launch Locally
```powershell
.\.venv\Scripts\python.exe app\ui.py
```
Or double-click **`launch_ui.bat`**. Opens at `http://127.0.0.1:7861`.

---

## Online Deployment Architecture

Because this app runs **FFmpeg**, **Faster-Whisper**, and **Node.js/Remotion** on the backend, it deploys cleanly as a **Docker container** rather than static-only hosting:

- **Recommended Platforms**: **Railway**, **Render**, **Fly.io**, **Hugging Face Spaces (Docker)**, or **Google Cloud Run** (with 2–4 GB RAM minimum).
- **Storage**: Mount persistent storage to `/app/work` and `/app/Export` (or integrate S3/R2 for long-term media retention).
- **Heavy GPU Inference**: Offload SadTalker/MuseTalk to Google Colab T4 (`notebooks/ai_lipsync_colab.ipynb`) or a dedicated GPU worker, and use `RUNWAY_API_KEY` / `KLING_API_KEY` in environment variables for cloud T2V/I2V.

### Run with Docker
```bash
docker build -t divine-ai-studio .
docker run -p 7861:7861 --env-file .env.example divine-ai-studio
```

---

## Environment Variables

Copy `.env.example` to `.env` (never commit `.env`):
- `PORT` / `HOST`: Optional server bind overrides (auto-set by cloud hosts).
- `RUNWAY_API_KEY`, `KLING_API_KEY`: Optional cloud video provider keys.
- `IG_ACCESS_TOKEN`, `IG_USER_ID`, `IG_APP_SECRET`, `IG_API_BASE`: Optional Instagram Insights (see `INSTAGRAM_SETUP.md`).
