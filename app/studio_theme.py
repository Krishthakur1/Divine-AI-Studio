"""Cyberpunk AI Creative Studio theme, persistent Dark/Light CSS, and Home Dashboard helpers."""

from __future__ import annotations

import base64
import io
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image

from media_utils import AVATARS_DIR, EXPORT_DIR, check_dependencies, check_disk_space

STUDIO_CSS = """
:root, body.cyber-dark, .cyber-dark {
  --bg-app: #070913;
  --bg-surface: rgba(15, 19, 38, 0.86);
  --bg-surface-solid: #10152b;
  --bg-elevated: rgba(24, 30, 58, 0.92);
  --bg-input: #0b0f20;
  --text-primary: #f1f5f9;
  --text-secondary: #94a3b8;
  --accent-primary: #8b5cf6;
  --accent-secondary: #a855f7;
  --accent-cyan: #22d3ee;
  --border-subtle: rgba(139, 92, 246, 0.28);
  --border-strong: rgba(34, 211, 238, 0.45);
  --shadow-card: 0 12px 32px rgba(0, 0, 0, 0.45), 0 0 24px rgba(139, 92, 246, 0.10);
  --btn-gradient: linear-gradient(135deg, #7c3aed 0%, #a855f7 55%, #06b6d4 100%);
}

body.cyber-light, .cyber-light {
  --bg-app: #f5f3ff;
  --bg-surface: rgba(255, 255, 255, 0.92);
  --bg-surface-solid: #ffffff;
  --bg-elevated: #ede9fe;
  --bg-input: #ffffff;
  --text-primary: #1e1b4b;
  --text-secondary: #4c1d95;
  --accent-primary: #7c3aed;
  --accent-secondary: #9333ea;
  --accent-cyan: #0891b2;
  --border-subtle: rgba(124, 58, 237, 0.22);
  --border-strong: rgba(124, 58, 237, 0.50);
  --shadow-card: 0 10px 28px rgba(76, 29, 149, 0.08);
  --btn-gradient: linear-gradient(135deg, #6d28d9 0%, #7c3aed 60%, #0891b2 100%);
}

body, .gradio-container {
  background: var(--bg-app) !important;
  color: var(--text-primary) !important;
  font-family: "Inter", "Segoe UI", system-ui, -apple-system, sans-serif !important;
  transition: background 0.25s ease, color 0.25s ease;
}

.gradio-container {
  max-width: 1420px !important;
  margin: 0 auto !important;
  padding: 16px 22px 36px !important;
}

/* Header bar */
.studio-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 14px 20px;
  border-radius: 16px;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  box-shadow: var(--shadow-card);
  backdrop-filter: blur(12px);
  margin-bottom: 14px;
}

.studio-brand {
  display: flex;
  align-items: center;
  gap: 12px;
}

.studio-logo-badge {
  width: 40px;
  height: 40px;
  border-radius: 11px;
  background: var(--btn-gradient);
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 900;
  font-size: 18px;
  color: #ffffff;
  box-shadow: 0 0 16px rgba(139, 92, 246, 0.45);
}

.studio-title {
  font-size: 19px;
  font-weight: 800;
  letter-spacing: 0.4px;
  color: var(--text-primary);
}

.studio-subtitle {
  font-size: 12px;
  color: var(--text-secondary);
}

/* Cards & Dashboard */
.cyber-card {
  background: var(--bg-surface) !important;
  border: 1px solid var(--border-subtle) !important;
  border-radius: 16px !important;
  padding: 18px !important;
  box-shadow: var(--shadow-card) !important;
  backdrop-filter: blur(10px);
  transition: border-color 0.2s ease, transform 0.2s ease;
}

.cyber-card:hover {
  border-color: var(--border-strong) !important;
}

.dashboard-grid {
  display: grid;
  grid-template-columns: 1.35fr 0.85fr;
  gap: 18px;
  margin-bottom: 16px;
}

@media (max-width: 960px) {
  .dashboard-grid { grid-template-columns: 1fr; }
}

.mascot-card {
  display: flex;
  align-items: center;
  gap: 20px;
  padding: 20px;
  border-radius: 18px;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  box-shadow: var(--shadow-card);
}

.mascot-avatar-wrap {
  position: relative;
  width: 150px;
  height: 150px;
  flex-shrink: 0;
  border-radius: 18px;
  background: radial-gradient(circle at 50% 35%, rgba(139, 92, 246, 0.28), rgba(34, 211, 238, 0.08));
  border: 1px solid var(--border-strong);
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
}

.mascot-avatar-wrap img {
  width: 142px;
  height: 142px;
  object-fit: contain;
  animation: cyberFloat 4.5s ease-in-out infinite;
}

@keyframes cyberFloat {
  0%, 100% { transform: translateY(0px); }
  50% { transform: translateY(-4px); }
}

.status-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 12px;
  margin-top: 12px;
}

.stat-pill {
  padding: 12px 14px;
  border-radius: 12px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
}

.stat-label {
  font-size: 11px;
  text-transform: uppercase;
  letter-spacing: 0.7px;
  color: var(--text-secondary);
  margin-bottom: 4px;
}

.stat-value {
  font-size: 14px;
  font-weight: 700;
  color: var(--text-primary);
}

.recent-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 10px;
}

.recent-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 9px 12px;
  border-radius: 10px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  font-size: 13px;
}

/* Gradio component overrides for consistent Dark/Light theming */
.tabs > .tab-nav {
  background: var(--bg-surface) !important;
  border: 1px solid var(--border-subtle) !important;
  border-radius: 14px !important;
  padding: 6px !important;
  gap: 6px !important;
  margin-bottom: 14px !important;
  flex-wrap: wrap !important;
}

.tabs > .tab-nav > button {
  color: var(--text-secondary) !important;
  border-radius: 10px !important;
  padding: 8px 14px !important;
  font-weight: 600 !important;
  border: 1px solid transparent !important;
  transition: all 0.18s ease !important;
}

.tabs > .tab-nav > button.selected {
  background: var(--btn-gradient) !important;
  color: #ffffff !important;
  box-shadow: 0 4px 14px rgba(139, 92, 246, 0.35) !important;
}

button.primary {
  background: var(--btn-gradient) !important;
  color: #ffffff !important;
  border: none !important;
  border-radius: 11px !important;
  font-weight: 700 !important;
  box-shadow: 0 4px 16px rgba(139, 92, 246, 0.35) !important;
  transition: transform 0.15s ease, box-shadow 0.15s ease !important;
}

button.primary:hover {
  transform: translateY(-1px);
  box-shadow: 0 6px 22px rgba(34, 211, 238, 0.38) !important;
}

button.secondary {
  background: var(--bg-elevated) !important;
  color: var(--text-primary) !important;
  border: 1px solid var(--border-subtle) !important;
  border-radius: 11px !important;
}

input, textarea, select, .wrap, .block {
  border-color: var(--border-subtle) !important;
}

.block {
  background: var(--bg-surface) !important;
  border-radius: 14px !important;
}

input, textarea {
  background: var(--bg-input) !important;
  color: var(--text-primary) !important;
}

label > span, .gr-prose, .markdown-text, p, h1, h2, h3, h4, li, td, th {
  color: var(--text-primary) !important;
}

table {
  border-color: var(--border-subtle) !important;
}
"""

THEME_INIT_JS = """
() => {
  const saved = localStorage.getItem('reel_studio_theme') || 'dark';
  const apply = (mode) => {
    document.body.classList.remove('cyber-dark', 'cyber-light');
    document.body.classList.add(mode === 'light' ? 'cyber-light' : 'cyber-dark');
    localStorage.setItem('reel_studio_theme', mode);
  };
  apply(saved);
  window.__toggleCyberTheme = () => {
    const next = document.body.classList.contains('cyber-light') ? 'dark' : 'light';
    apply(next);
    return next === 'light' ? 'Switch to Dark Theme' : 'Switch to Light Theme';
  };
}
"""


def get_gpu_status() -> dict[str, Any]:
    """Query real GPU name and VRAM via nvidia-smi without fabricating values."""
    try:
        res = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0 and res.stdout.strip():
            parts = [p.strip() for p in res.stdout.strip().splitlines()[0].split(",")]
            if len(parts) >= 3:
                return {
                    "available": True,
                    "name": parts[0],
                    "vram_used_mb": int(parts[1]),
                    "vram_total_mb": int(parts[2]),
                    "detail": f"{parts[0]} ({parts[1]}/{parts[2]} MB VRAM)",
                }
    except Exception:
        pass
    return {"available": False, "name": "CPU Fallback", "detail": "CUDA GPU not detected via nvidia-smi"}


def get_recent_exports(limit: int = 5) -> list[dict[str, Any]]:
    if not EXPORT_DIR.is_dir():
        return []
    files = sorted(
        (f for f in EXPORT_DIR.glob("*.mp4") if f.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )[:limit]
    out: list[dict[str, Any]] = []
    for f in files:
        st = f.stat()
        out.append({
            "name": f.name,
            "size_mb": round(st.st_size / (1024 * 1024), 2),
            "modified": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
        })
    return out


def get_mascot_data_uri() -> str:
    """Composite Aria Cyberpunk avatar head + rest mouth into a base64 PNG data URI."""
    for pack in ("aria_cyber", "demo"):
        head_p = AVATARS_DIR / pack / "head_happy.png"
        if not head_p.is_file():
            head_p = AVATARS_DIR / pack / "head_neutral.png"
        mouth_p = AVATARS_DIR / pack / "mouth_X.png"
        if head_p.is_file():
            base = Image.open(head_p).convert("RGBA")
            if mouth_p.is_file():
                base = Image.alpha_composite(base, Image.open(mouth_p).convert("RGBA"))
            base = base.resize((280, 280), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            base.save(buf, format="PNG")
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            return f"data:image/png;base64,{b64}"
    return ""


def build_dashboard_html(
    processing_status: str = "Idle — Ready for new Reel",
    last_export: str | None = None,
) -> str:
    gpu = get_gpu_status()
    _, disk_msg = check_disk_space(min_free_gb=0.5)
    deps = check_dependencies()
    recent = get_recent_exports(limit=5)
    mascot_uri = get_mascot_data_uri()

    rhubarb_txt = "Rhubarb 1.14 (Phoneme)" if deps.get("rhubarb", {}).get("ok") else "RMS Fallback"
    remotion_txt = "Ready" if deps.get("remotion", {}).get("ok") else "Missing"
    latest_exp = last_export or (recent[0]["name"] if recent else "No exports yet")

    recent_html = ""
    if recent:
        for item in recent:
            recent_html += (
                f"<div class='recent-item'>"
                f"<span>🎬 <b>{item['name']}</b></span>"
                f"<span style='color:var(--text-secondary)'>{item['size_mb']} MB · {item['modified']}</span>"
                f"</div>"
            )
    else:
        recent_html = "<div class='recent-item'><span>No exported Reels yet. Start a New Project below!</span></div>"

    mascot_img = f"<img src='{mascot_uri}' alt='Aria Cyberpunk AI Assistant' />" if mascot_uri else ""

    return f"""
    <div class='dashboard-grid'>
      <div class='mascot-card'>
        <div class='mascot-avatar-wrap'>{mascot_img}</div>
        <div style='flex:1'>
          <div style='font-size:12px; text-transform:uppercase; letter-spacing:1px; color:var(--accent-cyan); font-weight:700;'>
            AI Creative Assistant · Aria
          </div>
          <h2 style='margin:4px 0 8px; font-size:22px;'>Welcome to AI Instagram Reels Studio</h2>
          <p style='margin:0 0 12px; color:var(--text-secondary); font-size:14px; line-height:1.5;'>
            100% local, privacy-first 1080×1920 vertical video studio. Trim dead-air silences, transcribe Hinglish
            with word-level timing, animate your Cyberpunk anime avatar, mix ducked BGM/SFX, and export Instagram-ready MP4s.
          </p>
          <div class='status-grid'>
            <div class='stat-pill'>
              <div class='stat-label'>GPU Status</div>
              <div class='stat-value'>{gpu['detail']}</div>
            </div>
            <div class='stat-pill'>
              <div class='stat-label'>Processing Status</div>
              <div class='stat-value'>{processing_status}</div>
            </div>
            <div class='stat-pill'>
              <div class='stat-label'>Latest Export</div>
              <div class='stat-value'>{latest_exp}</div>
            </div>
            <div class='stat-pill'>
              <div class='stat-label'>Pipeline Health</div>
              <div class='stat-value'>Remotion: {remotion_txt} · {rhubarb_txt}</div>
            </div>
          </div>
        </div>
      </div>

      <div class='cyber-card'>
        <div style='display:flex; justify-content:space-between; align-items:center;'>
          <h3 style='margin:0; font-size:16px;'>Recent Exports (Export/)</h3>
          <span style='font-size:12px; color:var(--text-secondary)'>{disk_msg}</span>
        </div>
        <div class='recent-list'>{recent_html}</div>
      </div>
    </div>
    """
