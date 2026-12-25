"""Rhubarb Lip Sync wrapper for lightweight CPU anime/2D avatar mouth shapes + auto-blinks.

Generates a Remotion-ready JSON timeline with:
- Viseme cues (X, A, B, C, D, E, F, G, H) timed to your voice
- Natural blink windows every ~2.8-4.5s (strictly within audio duration)
- Non-overlapping expression cues (neutral, happy, surprised, serious) from English & Hinglish keywords
- Approximate RMS audio-energy fallback when Rhubarb is unavailable (clearly labeled as non-phoneme)
"""

from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from media_utils import (
    cleanup_job_dir,
    create_job_dir,
    ensure_not_raw_overwrite,
    ensure_work_dir,
    get_duration,
    get_ffmpeg,
    get_rhubarb,
    has_audio_stream,
    run_cmd,
    validate_audio_file,
)

VALID_SHAPES = {"X", "A", "B", "C", "D", "E", "F", "G", "H"}
VALID_EMOTIONS = {"neutral", "happy", "surprised", "serious"}

# Disjoint keyword sets across expressions (including English & Roman Hinglish)
EXPRESSION_KEYWORDS: dict[str, set[str]] = {
    "happy": {
        "amazing", "awesome", "love", "great", "best", "happy", "win", "fun", "yay", "crazy", "insane",
        "khush", "mast", "badhiya", "badiya", "shukriya", "pyaar", "maza", "zabardast", "jeet", "kamaal",
    },
    "surprised": {
        "wow", "wait", "what", "secret", "shock", "stop", "actually", "truth", "really",
        "kya", "arey", "sach", "sachchi", "baap", "hairan", "ruko", "dekho",
    },
    "serious": {
        "warning", "mistake", "important", "problem", "fail", "wrong", "focus", "never", "rule",
        "dhyan", "galti", "zaroori", "khabardar", "galat", "mushkil", "socho", "samjho", "kabhi",
    },
}


def extract_16k_wav(audio_path: Path, wav_path: Path) -> Path:
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    run_cmd([
        get_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(audio_path), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
        str(wav_path),
    ])
    return wav_path


def generate_blinks(duration_s: float, seed: int = 42) -> list[list[float]]:
    """Return [[start_s, end_s], ...] natural blink intervals strictly within [0, duration_s]."""
    if duration_s <= 0.4:
        return []
    rng = random.Random(seed)
    blinks: list[list[float]] = []
    t = rng.uniform(1.2, min(2.4, duration_s * 0.5))
    while t < duration_s - 0.2:
        dur = rng.uniform(0.11, 0.16)
        end_t = min(duration_s, t + dur)
        if end_t - t >= 0.05:
            blinks.append([round(t, 3), round(end_t, 3)])
        t += rng.uniform(2.8, 4.6)
    return blinks


def infer_expressions(transcript_path: Path | None, duration_s: float) -> list[dict[str, Any]]:
    """Derive non-overlapping emotion switches from transcript words (default: neutral)."""
    dur = round(max(0.0, duration_s), 3)
    if dur <= 0:
        return []
    default_cues: list[dict[str, Any]] = [{"start": 0.0, "end": dur, "emotion": "neutral"}]
    if not transcript_path or not transcript_path.is_file():
        return default_cues

    try:
        data = json.loads(transcript_path.read_text(encoding="utf-8"))
    except Exception:
        return default_cues

    words = data.get("words", [])
    detected: list[dict[str, Any]] = []
    for w in words:
        token = str(w.get("word", "")).strip().lower().strip(".,!?;:\"'()[]")
        if not token:
            continue
        for emotion, kws in EXPRESSION_KEYWORDS.items():
            if token in kws:
                try:
                    w_start = float(w["start"])
                    w_end = float(w["end"])
                except (KeyError, TypeError, ValueError):
                    break
                start = max(0.0, min(dur, w_start - 0.1))
                end = max(start, min(dur, w_end + 1.8))
                if end - start < 0.15:
                    break
                if detected and start < detected[-1]["end"]:
                    # Avoid overlapping or contradictory expression cues
                    continue
                detected.append({"start": round(start, 3), "end": round(end, 3), "emotion": emotion})
                break

    if not detected:
        return default_cues

    # Fill gaps with neutral so timeline is continuous and non-overlapping
    timeline: list[dict[str, Any]] = []
    cursor = 0.0
    for d in detected:
        if d["start"] > cursor + 0.02:
            timeline.append({"start": round(cursor, 3), "end": d["start"], "emotion": "neutral"})
        elif d["start"] < cursor:
            d["start"] = round(cursor, 3)
        if d["end"] > d["start"]:
            timeline.append(d)
            cursor = d["end"]
    if cursor < dur - 0.02:
        timeline.append({"start": round(cursor, 3), "end": dur, "emotion": "neutral"})
    return timeline or default_cues


def normalize_mouth_cues(cues: list[dict[str, Any]], duration_s: float) -> list[dict[str, Any]]:
    """Clamp mouth cues to [0, duration_s], sort chronologically, and remove overlaps."""
    dur = max(0.0, float(duration_s))
    cleaned: list[dict[str, Any]] = []
    raw_sorted = sorted(cues, key=lambda c: float(c.get("start", 0.0)))
    prev_end = 0.0
    for c in raw_sorted:
        try:
            start = max(prev_end, min(dur, float(c.get("start", 0.0))))
            end = max(start, min(dur, float(c.get("end", start))))
        except (TypeError, ValueError):
            continue
        if end <= start:
            continue
        val = str(c.get("value", "X")).upper()
        if val not in VALID_SHAPES:
            val = "X"
        cleaned.append({"start": round(start, 3), "end": round(end, 3), "value": val})
        prev_end = end
    return cleaned


def _merge_identical_cues(cues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    for c in cues:
        if merged and merged[-1]["value"] == c["value"] and c["start"] <= merged[-1]["end"] + 0.002:
            merged[-1]["end"] = round(max(merged[-1]["end"], c["end"]), 3)
        else:
            merged.append(dict(c))
    return merged


def smooth_mouth_cues(cues: list[dict[str, Any]], duration_s: float) -> list[dict[str, Any]]:
    """Post-process mouth cues: shift -0.04s, fill >0.2s silences with X, merge identical & <0.09s cues."""
    dur = max(0.0, float(duration_s))
    base = normalize_mouth_cues(cues, dur)
    if not base:
        return []

    # 1. Shift all cues 0.04s earlier (clamped >= 0)
    shifted: list[dict[str, Any]] = []
    for c in base:
        s = max(0.0, round(float(c["start"]) - 0.04, 3))
        e = max(0.0, round(float(c["end"]) - 0.04, 3))
        if e > s:
            shifted.append({"start": s, "end": e, "value": c["value"]})

    # 2. Fill silences longer than 0.2s with shape X
    with_silences: list[dict[str, Any]] = []
    cursor = 0.0
    for c in shifted:
        if c["start"] - cursor > 0.2:
            with_silences.append({"start": round(cursor, 3), "end": round(c["start"], 3), "value": "X"})
        with_silences.append(c)
        cursor = max(cursor, c["end"])
    if dur - cursor > 0.2:
        with_silences.append({"start": round(cursor, 3), "end": round(dur, 3), "value": "X"})

    # 3. Merge consecutive identical shapes
    merged = _merge_identical_cues(with_silences)

    # 4. Merge cues shorter than 0.09s into the previous cue
    filtered: list[dict[str, Any]] = []
    for c in merged:
        if filtered and (c["end"] - c["start"]) < 0.09:
            filtered[-1]["end"] = round(max(filtered[-1]["end"], c["end"]), 3)
        else:
            filtered.append(dict(c))

    return _merge_identical_cues(filtered)


def fallback_energy_visemes(wav_path: Path, duration_s: float) -> list[dict[str, Any]]:
    """Lightweight RMS audio-energy mouth animation fallback when Rhubarb is unavailable."""
    import wave
    import numpy as np

    with wave.open(str(wav_path), "rb") as wf:
        rate = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    if not raw:
        return [{"start": 0.0, "end": round(duration_s, 3), "value": "X"}] if duration_s > 0 else []

    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    step = max(1, int(rate * 0.06))
    cues: list[dict[str, Any]] = []
    for i in range(0, len(samples), step):
        chunk = samples[i : i + step]
        rms = float(np.sqrt(np.mean(chunk ** 2))) if len(chunk) else 0.0
        if rms < 0.025:
            shape = "X"
        elif rms < 0.065:
            shape = "B"
        elif rms < 0.12:
            shape = "C"
        else:
            shape = "D"
        t0 = round(i / rate, 3)
        t1 = round(min(duration_s, (i + step) / rate), 3)
        if t1 <= t0:
            continue
        if cues and cues[-1]["value"] == shape:
            cues[-1]["end"] = t1
        else:
            cues.append({"start": t0, "end": t1, "value": shape})
    return normalize_mouth_cues(cues, duration_s)


def generate_lipsync(
    audio_path: Path,
    output_json: Path | None = None,
    transcript_path: Path | None = None,
    dialog_text: str | None = None,
    allow_fallback: bool = True,
) -> Path:
    audio_path = Path(audio_path)
    if not audio_path.is_file():
        raise FileNotFoundError(f"Audio/video file not found: {audio_path}")
    if not has_audio_stream(audio_path):
        raise ValueError(f"Input has no audio stream for lip-sync: {audio_path}")

    out = Path(output_json) if output_json else (ensure_work_dir() / f"{audio_path.stem}.lipsync.json")
    ensure_not_raw_overwrite(out)

    tmp_job = create_job_dir("lipsync")
    try:
        wav_path = extract_16k_wav(audio_path, tmp_job / "input_16k.wav")
        validate_audio_file(wav_path)
        duration_s = get_duration(wav_path)
        if duration_s <= 0:
            raise ValueError(f"Invalid audio duration ({duration_s}s) for lip-sync: {audio_path}")

        rhubarb = get_rhubarb()
        engine = "rhubarb"
        is_phoneme_accurate = True
        engine_description = "Rhubarb Lip Sync (phoneme-based mouth cues)"
        fallback_reason: str | None = None
        mouth_cues: list[dict[str, Any]] = []

        if rhubarb:
            raw_out = tmp_job / "rhubarb_raw.json"
            cmd = [rhubarb, "-f", "json", "-o", str(raw_out), "-r", "phonetic"]
            if dialog_text and dialog_text.strip():
                dlg = tmp_job / "dialog.txt"
                dlg.write_text(dialog_text.strip(), encoding="utf-8")
                cmd += ["-d", str(dlg)]
            cmd.append(str(wav_path))
            try:
                res = subprocess.run(
                    cmd,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    capture_output=True,
                    timeout=120,
                )
                if res.returncode != 0:
                    raise RuntimeError(res.stderr.strip() or res.stdout.strip() or f"exit code {res.returncode}")
                raw_data = json.loads(raw_out.read_text(encoding="utf-8"))
                mouth_cues = normalize_mouth_cues(raw_data.get("mouthCues", []), duration_s)
            except Exception as exc:
                if not allow_fallback:
                    raise RuntimeError(f"Rhubarb Lip Sync failed: {exc}") from exc
                fallback_reason = f"Rhubarb failed ({exc}); used RMS audio-energy fallback."
                engine = "rms_fallback"
                is_phoneme_accurate = False
                engine_description = "Approximate audio-energy mouth animation (RMS fallback — not phoneme-accurate)"
                mouth_cues = fallback_energy_visemes(wav_path, duration_s)
        else:
            engine = "rms_fallback"
            is_phoneme_accurate = False
            engine_description = "Approximate audio-energy mouth animation (RMS fallback — not phoneme-accurate)"
            fallback_reason = "Rhubarb executable not found in tools/rhubarb/ or PATH."
            mouth_cues = fallback_energy_visemes(wav_path, duration_s)

        mouth_cues = smooth_mouth_cues(mouth_cues, duration_s)

        payload = {
            "engine": engine,
            "is_phoneme_accurate": is_phoneme_accurate,
            "engine_description": engine_description,
            "fallback_reason": fallback_reason,
            "audio": str(audio_path),
            "duration_s": round(duration_s, 3),
            "mouthCues": mouth_cues,
            "blinks": generate_blinks(duration_s),
            "expressions": infer_expressions(transcript_path, duration_s),
        }

        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return out
    finally:
        cleanup_job_dir(tmp_job)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate 2D anime lip-sync viseme timeline JSON.")
    parser.add_argument("audio", type=Path, help="Input voice note or video file.")
    parser.add_argument("-o", "--output", type=Path, default=None)
    parser.add_argument("--transcript", type=Path, default=None, help="Optional .transcript.json for expression cues.")
    args = parser.parse_args()

    out = generate_lipsync(args.audio, output_json=args.output, transcript_path=args.transcript)
    data = json.loads(out.read_text(encoding="utf-8"))
    print(f"Lip-sync generated ({data['engine']}): {len(data['mouthCues'])} mouth cues -> {out}")
    print(f"  Mode: {data['engine_description']}")


if __name__ == "__main__":
    main()
