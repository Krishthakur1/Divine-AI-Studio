"""Spiritual Voice Text-to-Speech backend using edge-tts + FFmpeg 48 kHz WAV conversion."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import edge_tts

sys.path.insert(0, str(Path(__file__).resolve().parent))
from media_utils import (
    ensure_not_raw_overwrite,
    get_duration,
    get_ffmpeg,
    run_cmd,
    validate_audio_file,
)

SPIRITUAL_PRESETS: dict[str, dict[str, str]] = {
    "devi": {
        "label": "Devi (Calm Female)",
        "voice": "hi-IN-SwaraNeural",
        "rate": "-15%",
        "pitch": "-8Hz",
    },
    "sage": {
        "label": "Sage (Deep Male)",
        "voice": "hi-IN-MadhurNeural",
        "rate": "-18%",
        "pitch": "-12Hz",
    },
}


async def _synthesize_mp3(text: str, voice: str, rate: str, pitch: str, mp3_path: Path) -> None:
    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
    await communicate.save(str(mp3_path))


def generate_spiritual_tts(
    text: str,
    output_wav_path: Path,
    preset: str = "devi",
) -> dict[str, Any]:
    """Synthesize Hindi/Hinglish spiritual speech via edge-tts and convert to 48 kHz mono WAV."""
    clean_text = (text or "").strip()
    if not clean_text:
        raise ValueError("Please enter Hindi or Hinglish text to synthesize.")

    key = (preset or "devi").strip().lower()
    if key not in SPIRITUAL_PRESETS:
        raise ValueError(f"Unknown preset '{preset}'. Choose 'devi' or 'sage'.")

    cfg = SPIRITUAL_PRESETS[key]
    out_wav = Path(output_wav_path)
    ensure_not_raw_overwrite(out_wav)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    tmp_mp3 = out_wav.with_suffix(".tmp.mp3")

    try:
        asyncio.run(_synthesize_mp3(clean_text, cfg["voice"], cfg["rate"], cfg["pitch"], tmp_mp3))
        if not tmp_mp3.is_file() or tmp_mp3.stat().st_size < 128:
            raise RuntimeError("edge-tts produced an empty audio file.")
        run_cmd([
            get_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(tmp_mp3), "-vn", "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le",
            str(out_wav),
        ], timeout=120)
        validate_audio_file(out_wav)
    finally:
        tmp_mp3.unlink(missing_ok=True)

    return {
        "output": str(out_wav),
        "duration_s": round(get_duration(out_wav), 2),
        "preset": cfg["label"],
        "voice": cfg["voice"],
    }
