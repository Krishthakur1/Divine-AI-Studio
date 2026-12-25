"""Transcribe video/audio with faster-whisper into word-level JSON, SRT, and stylized ASS captions.

Designed for Hinglish (Hindi + English) and 8 GB RAM / 4 GB VRAM hardware:
- Explicitly sets task="transcribe" (never translates speech into English)
- Supports Auto Detect, Hindi ("hi"), and English ("en") with configurable initial_prompt
- Supports Roman Hinglish transliteration while preserving original Whisper text & word timestamps
- Falls back safely to CPU int8 if CUDA runtime DLLs or VRAM are unavailable
- Releases model memory after transcription
"""

from __future__ import annotations

import argparse
import gc
import json
import re
import sys
import wave
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from media_utils import (
    cleanup_job_dir,
    create_job_dir,
    ensure_work_dir,
    get_ffmpeg,
    has_audio_stream,
    load_style,
    run_cmd,
)

DEFAULT_ROMAN_HINGLISH_PROMPT = (
    "Yeh ek Hinglish video hai, jisme Hindi aur English mix hai, "
    "jaise Instagram Reels, AI, coding, tips aur tricks."
)
DEFAULT_DEVANAGARI_HINGLISH_PROMPT = (
    "यह एक Hinglish वीडियो है, जिसमें हिंदी और English दोनों शब्द mix हैं, "
    "जैसे Instagram Reels, AI, coding और tips."
)

# Common Hindi words for natural Roman Hinglish spelling
_COMMON_HI_ROMAN: dict[str, str] = {
    "है": "hai",
    "हैं": "hain",
    "हूँ": "hoon",
    "हूं": "hoon",
    "हो": "ho",
    "था": "tha",
    "थी": "thi",
    "थे": "the",
    "थीं": "thin",
    "मैं": "main",
    "में": "mein",
    "मे": "mein",
    "नहीं": "nahin",
    "नही": "nahi",
    "क्या": "kya",
    "और": "aur",
    "यह": "yeh",
    "ये": "yeh",
    "वह": "woh",
    "वो": "woh",
    "तो": "to",
    "भी": "bhi",
    "को": "ko",
    "का": "ka",
    "की": "ki",
    "के": "ke",
    "से": "se",
    "पर": "par",
    "एक": "ek",
    "आप": "aap",
    "हम": "hum",
    "तुम": "tum",
    "कैसे": "kaise",
    "कैसा": "kaisa",
    "कैसी": "kaisi",
    "क्यों": "kyon",
    "क्योंकि": "kyunki",
    "जब": "jab",
    "तब": "tab",
    "अब": "ab",
    "अभी": "abhi",
    "यहाँ": "yahan",
    "यहां": "yahan",
    "वहाँ": "wahan",
    "वहां": "wahan",
    "कहाँ": "kahan",
    "कहां": "kahan",
    "बहुत": "bahut",
    "अच्छा": "achha",
    "अच्छे": "achhe",
    "अच्छी": "achhi",
    "ठीक": "theek",
    "बात": "baat",
    "काम": "kaam",
    "लोग": "log",
    "समय": "samay",
    "तरह": "tarah",
    "लिए": "liye",
    "साथ": "saath",
    "करना": "karna",
    "करते": "karte",
    "करती": "karti",
    "करो": "karo",
    "किया": "kiya",
    "होता": "hota",
    "होती": "hoti",
    "होते": "hote",
    "रहा": "raha",
    "रही": "rahi",
    "रहे": "rahe",
    "गया": "gaya",
    "गई": "gayi",
    "गए": "gaye",
    "सकता": "sakta",
    "सकती": "sakti",
    "सकते": "sakte",
    "चाहिए": "chahiye",
    "लेकिन": "lekin",
    "अगर": "agar",
    "इस": "is",
    "उस": "us",
    "इन": "in",
    "उन": "un",
    "जो": "jo",
    "कुछ": "kuch",
    "सब": "sab",
    "कोई": "koi",
    "सिर्फ": "sirf",
    "बस": "bas",
    "फिर": "phir",
    "ही": "hi",
    "तक": "tak",
    "अपना": "apna",
    "अपने": "apne",
    "अपनी": "apni",
    "मुझे": "mujhe",
    "तुम्हें": "tumhein",
    "आपको": "aapko",
    "हमें": "humein",
    "उनको": "unko",
    "इसको": "isko",
    "आज": "aaj",
    "कल": "kal",
    "पता": "pata",
    "समझ": "samajh",
    "देखो": "dekho",
    "सुनो": "suno",
    "बताओ": "batao",
    "चलो": "chalo",
    "यार": "yaar",
    "भाई": "bhai",
    "दोस्त": "dost",
}

_DEVA_VOWELS: dict[str, str] = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo",
    "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "ऑ": "o", "ॲ": "ae",
}

_DEVA_MATRAS: dict[str, str] = {
    "ा": "a", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo",
    "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ॉ": "o", "ॅ": "ae",
}

_DEVA_CONSONANTS: dict[str, str] = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ng",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "ny",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "v",
    "श": "sh", "ष": "sh", "स": "s", "ह": "h",
    "ळ": "l",
    "क़": "q", "ख़": "kh", "ग़": "gh", "ज़": "z", "ड़": "r", "ढ़": "rh", "फ़": "f", "य़": "y",
}

_DEVA_DIGITS: dict[str, str] = {
    "०": "0", "१": "1", "२": "2", "३": "3", "४": "4",
    "५": "5", "६": "6", "७": "7", "८": "8", "९": "9",
}

_DEVA_RE = re.compile(r"[\u0900-\u097F]+")


def _transliterate_deva_word(word: str) -> str:
    if word in _COMMON_HI_ROMAN:
        return _COMMON_HI_ROMAN[word]

    # Pre-normalize nukta pairs (consonant + \u093c)
    chars: list[str] = []
    i = 0
    while i < len(word):
        if i + 1 < len(word) and word[i + 1] == "\u093c" and (word[i] + "\u093c") in _DEVA_CONSONANTS:
            chars.append(word[i] + "\u093c")
            i += 2
        else:
            chars.append(word[i])
            i += 1

    out: list[str] = []
    n = len(chars)
    idx = 0
    while idx < n:
        ch = chars[idx]
        if ch in _DEVA_DIGITS:
            out.append(_DEVA_DIGITS[ch])
            idx += 1
            continue
        if ch in _DEVA_VOWELS:
            out.append(_DEVA_VOWELS[ch])
            idx += 1
            continue
        if ch in _DEVA_CONSONANTS:
            # Handle common conjuncts क्ष, त्र, ज्ञ
            if idx + 2 < n and chars[idx + 1] == "्":
                conj = ch + chars[idx + 2]
                if conj == "कष":
                    base = "ksh"
                    idx += 2
                    ch = chars[idx]
                elif conj == "तर":
                    base = "tr"
                    idx += 2
                    ch = chars[idx]
                elif conj == "जञ":
                    base = "gy"
                    idx += 2
                    ch = chars[idx]
                else:
                    base = _DEVA_CONSONANTS[ch]
            else:
                base = _DEVA_CONSONANTS[ch]

            out.append(base)
            nxt = chars[idx + 1] if idx + 1 < n else ""
            if nxt == "्":
                # Virama suppresses inherent 'a'
                idx += 2
                continue
            if nxt in _DEVA_MATRAS:
                out.append(_DEVA_MATRAS[nxt])
                idx += 2
                continue
            # Inherent 'a' unless at word end (modern Hindi schwa deletion)
            if idx + 1 < n and nxt not in {"ं", "ँ", "ः", "।", "॥"}:
                out.append("a")
            elif idx + 1 < n and nxt in {"ं", "ँ"}:
                out.append("a")
            idx += 1
            continue

        if ch in _DEVA_MATRAS:
            out.append(_DEVA_MATRAS[ch])
        elif ch in {"ं", "ँ"}:
            out.append("n")
        elif ch == "ः":
            out.append("h")
        elif ch in {"।", "॥"}:
            out.append(".")
        elif ch == "ऽ":
            pass
        else:
            out.append(ch)
        idx += 1

    return "".join(out)


def devanagari_to_roman(text: str) -> str:
    """Transliterate Devanagari spans to Roman Hinglish while preserving English/punctuation."""
    if not text:
        return text
    return _DEVA_RE.sub(lambda m: _transliterate_deva_word(m.group(0)), text)


def apply_caption_script(words: list[dict[str, Any]], caption_script: str = "original") -> list[dict[str, Any]]:
    """Return a copy of word entries formatted for the requested caption script without altering timestamps.

    caption_script:
    - "original": restore original Whisper text (if original_word is stored)
    - "devanagari_hinglish": preserve Devanagari + English text from Whisper
    - "roman_hinglish": transliterate Devanagari tokens to Roman Hinglish, keeping English words & timestamps
    """
    result: list[dict[str, Any]] = []
    for w in words:
        orig = str(w.get("original_word", w.get("word", "")))
        if caption_script == "roman_hinglish":
            rendered = devanagari_to_roman(orig)
        else:
            rendered = orig
        entry = {
            **w,
            "word": rendered,
            "original_word": orig,
        }
        result.append(entry)
    return result


def hex_to_ass_color(hex_color: str, alpha: int = 0) -> str:
    """Convert #RRGGBB to ASS &HAABBGGRR format."""
    c = hex_color.lstrip("#")
    if len(c) != 6:
        raise ValueError(f"Expected #RRGGBB color, got: {hex_color}")
    r, g, b = c[0:2], c[2:4], c[4:6]
    return f"&H{alpha:02X}{b.upper()}{g.upper()}{r.upper()}"


def format_srt_time(seconds: float) -> str:
    total_ms = max(0, int(round(seconds * 1000)))
    ms = total_ms % 1000
    s = (total_ms // 1000) % 60
    m = (total_ms // 60000) % 60
    h = total_ms // 3600000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def format_ass_time(seconds: float) -> str:
    total_cs = max(0, int(round(seconds * 100)))
    cs = total_cs % 100
    s = (total_cs // 100) % 60
    m = (total_cs // 6000) % 60
    h = total_cs // 360000
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def extract_wav(media_path: Path, wav_path: Path) -> Path:
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        get_ffmpeg(),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(media_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(wav_path),
    ]
    run_cmd(cmd, timeout=120)
    return wav_path


def normalize_words(
    words: list[dict[str, Any]],
    warnings_out: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Ensure chronological, non-negative, non-overlapping word timestamps."""
    cleaned: list[dict[str, Any]] = []
    prev_end = 0.0
    adjusted_count = 0
    for w in words:
        text = str(w.get("word", "")).strip()
        if not text:
            continue
        try:
            start = float(w.get("start", prev_end))
            end = float(w.get("end", start + 0.25))
        except (TypeError, ValueError):
            start = prev_end
            end = prev_end + 0.25
        if start < 0.0:
            start = 0.0
            adjusted_count += 1
        if start < prev_end:
            start = prev_end
            adjusted_count += 1
        if end <= start:
            end = start + 0.06
            adjusted_count += 1
        entry: dict[str, Any] = {
            "word": text,
            "start": round(start, 3),
            "end": round(end, 3),
        }
        if "probability" in w and w["probability"] is not None:
            entry["probability"] = round(float(w["probability"]), 3)
        if w.get("estimated"):
            entry["estimated"] = True
        if "original_word" in w:
            entry["original_word"] = str(w["original_word"])
        cleaned.append(entry)
        prev_end = entry["end"]
    if adjusted_count and warnings_out is not None:
        warnings_out.append(f"Adjusted {adjusted_count} overlapping/invalid word timestamp(s) to preserve chronological order.")
    return cleaned


def chunk_words(words: list[dict], max_words: int = 3, max_gap: float = 0.65) -> list[list[dict]]:
    chunks: list[list[dict]] = []
    current: list[dict] = []
    size = max(1, int(max_words))
    for w in words:
        if current:
            gap = float(w["start"]) - float(current[-1]["end"])
            if len(current) >= size or gap > max_gap:
                chunks.append(current)
                current = []
        current.append(w)
    if current:
        chunks.append(current)
    return chunks


def write_srt(chunks: list[list[dict]], srt_path: Path, uppercase: bool = False) -> None:
    lines: list[str] = []
    for idx, ch in enumerate(chunks, start=1):
        start = format_srt_time(float(ch[0]["start"]))
        end = format_srt_time(float(ch[-1]["end"]))
        text = " ".join(str(w["word"]).strip() for w in ch if str(w["word"]).strip())
        if uppercase:
            text = text.upper()
        if text:
            lines.append(f"{idx}\n{start} --> {end}\n{text}\n")
    srt_path.write_text("\n".join(lines), encoding="utf-8")


def write_ass(chunks: list[list[dict]], ass_path: Path, style: dict) -> None:
    canvas = style.get("canvas", {})
    cap = style.get("captions", {})
    width = canvas.get("width", 1080)
    height = canvas.get("height", 1920)
    font = cap.get("font_family", "Arial Black")
    font_size = cap.get("font_size", 74)
    uppercase = cap.get("uppercase", True)
    primary = hex_to_ass_color(cap.get("primary_color", "#FFFFFF"))
    highlight = hex_to_ass_color(cap.get("highlight_color", "#FFD400"))
    outline = hex_to_ass_color(cap.get("outline_color", "#000000"))
    outline_w = cap.get("outline_width", 6)
    shadow = cap.get("shadow_depth", 3)
    margin_v = cap.get("margin_bottom", 380)
    margin_l = style.get("safe_zones", {}).get("left_px", 60)
    margin_r = style.get("safe_zones", {}).get("right_px", 140)
    pop_pct = int(round(cap.get("pop_scale", 1.08) * 100))

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Reel,{font},{font_size},{primary},{highlight},{outline},&H64000000,-1,0,0,0,100,100,1,0,1,{outline_w},{shadow},2,{margin_l},{margin_r},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []
    for ch in chunks:
        if not ch:
            continue
        for active_idx, active_word in enumerate(ch):
            ev_start = float(active_word["start"])
            ev_end = (
                float(ch[active_idx + 1]["start"])
                if active_idx + 1 < len(ch)
                else float(active_word["end"])
            )
            if ev_end <= ev_start:
                ev_end = ev_start + 0.08
            rendered_words: list[str] = []
            for j, w in enumerate(ch):
                token = str(w["word"]).strip().replace("{", "").replace("}", "")
                if not token:
                    continue
                if uppercase:
                    token = token.upper()
                if j == active_idx:
                    rendered_words.append(
                        f"{{\\c{highlight}\\fscx{pop_pct}\\fscy{pop_pct}}}{token}"
                        f"{{\\c{primary}\\fscx100\\fscy100}}"
                    )
                else:
                    rendered_words.append(token)
            if not rendered_words:
                continue
            line_text = " ".join(rendered_words)
            events.append(
                f"Dialogue: 0,{format_ass_time(ev_start)},{format_ass_time(ev_end)},Reel,,0,0,0,,{line_text}"
            )
    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def transcribe_media(
    input_path: Path,
    model_size: str = "base",
    language: str | None = None,
    device: str = "auto",
    style_path: Path | None = None,
    caption_script: str = "roman_hinglish",
    initial_prompt: str | None = None,
    beam_size: int = 5,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    input_path = Path(input_path)
    if not input_path.is_file():
        raise FileNotFoundError(f"Input media not found: {input_path}")
    if not has_audio_stream(input_path):
        raise ValueError(f"Input file has no audio stream to transcribe: {input_path}")

    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError(
            "faster-whisper is not installed in the active Python environment. "
            "Run: .\\.venv\\Scripts\\pip.exe install faster-whisper"
        ) from exc

    import numpy as np

    lang_arg = None if (not language or str(language).lower() == "auto") else str(language).strip().lower()
    prompt_arg = initial_prompt.strip() if isinstance(initial_prompt, str) and initial_prompt.strip() else None
    if prompt_arg is None and lang_arg in {None, "hi"}:
        if caption_script == "roman_hinglish":
            prompt_arg = DEFAULT_ROMAN_HINGLISH_PROMPT
        elif caption_script == "devanagari_hinglish":
            prompt_arg = DEFAULT_DEVANAGARI_HINGLISH_PROMPT

    target_out_dir = Path(output_dir) if output_dir else ensure_work_dir()
    target_out_dir.mkdir(parents=True, exist_ok=True)
    tmp_job = create_job_dir("transcribe")

    try:
        wav_path = extract_wav(input_path, tmp_job / f"{input_path.stem}.16k.wav")
        with wave.open(str(wav_path), "rb") as wf:
            raw_pcm = wf.readframes(wf.getnframes())
        if not raw_pcm:
            raise ValueError("Extracted audio is empty (0 frames).")
        audio_np = np.frombuffer(raw_pcm, dtype=np.int16).astype(np.float32) / 32768.0

        selected_device = device
        compute_type = "int8"
        if selected_device == "cuda":
            compute_type = "float16"
        elif selected_device == "auto":
            try:
                import ctranslate2

                if ctranslate2.get_cuda_device_count() > 0:
                    selected_device = "cuda"
                    compute_type = "float16"
                else:
                    selected_device = "cpu"
            except Exception:
                selected_device = "cpu"

        def _run_transcribe(target_device: str, target_compute: str):
            mdl = None
            try:
                mdl = WhisperModel(model_size, device=target_device, compute_type=target_compute)
                segs_gen, tr_info = mdl.transcribe(
                    audio_np,
                    task="transcribe",
                    language=lang_arg,
                    initial_prompt=prompt_arg,
                    beam_size=max(1, int(beam_size)),
                    word_timestamps=True,
                    vad_filter=True,
                    condition_on_previous_text=True,
                )
                return list(segs_gen), tr_info
            finally:
                if mdl is not None:
                    del mdl
                gc.collect()

        fallback_reason: str | None = None
        try:
            segments_done, info = _run_transcribe(selected_device, compute_type)
        except Exception as exc:
            err_l = str(exc).lower()
            if selected_device != "cpu" and any(
                k in err_l for k in ("cublas", "cudnn", "cuda", "dll", "cufft", "curand", "nvrtc", "out of memory")
            ):
                fallback_reason = f"CUDA runtime unavailable ({exc}); fell back to CPU int8."
                print(fallback_reason)
                selected_device = "cpu"
                compute_type = "int8"
                segments_done, info = _run_transcribe("cpu", "int8")
            else:
                raise

        seg_list: list[dict[str, Any]] = []
        raw_words: list[dict[str, Any]] = []
        for seg in segments_done:
            seg_start = max(0.0, float(seg.start or 0.0))
            seg_end = max(seg_start + 0.06, float(seg.end or (seg_start + 0.5)))
            seg_words: list[dict[str, Any]] = []

            if seg.words:
                for w in seg.words:
                    tok = str(w.word or "").strip()
                    if not tok:
                        continue
                    est = w.start is None or w.end is None
                    w_start = float(w.start) if w.start is not None else seg_start
                    w_end = float(w.end) if w.end is not None else max(w_start + 0.15, seg_end)
                    entry: dict[str, Any] = {
                        "word": tok,
                        "original_word": tok,
                        "start": round(w_start, 3),
                        "end": round(max(w_start + 0.05, w_end), 3),
                        "probability": round(float(w.probability or 0.0), 3),
                    }
                    if est:
                        entry["estimated"] = True
                    seg_words.append(entry)
                    raw_words.append(entry)
            elif seg.text and seg.text.strip():
                tokens = seg.text.strip().split()
                step = max(0.06, (seg_end - seg_start) / max(1, len(tokens)))
                for idx_t, tok in enumerate(tokens):
                    w_s = seg_start + idx_t * step
                    w_e = seg_start + (idx_t + 1) * step
                    entry = {
                        "word": tok,
                        "original_word": tok,
                        "start": round(w_s, 3),
                        "end": round(w_e, 3),
                        "probability": 0.0,
                        "estimated": True,
                    }
                    seg_words.append(entry)
                    raw_words.append(entry)

            seg_list.append(
                {
                    "start": round(seg_start, 3),
                    "end": round(seg_end, 3),
                    "text": (seg.text or "").strip(),
                    "words": seg_words,
                }
            )

        raw_words = normalize_words(raw_words)
        formatted_words = normalize_words(apply_caption_script(raw_words, caption_script=caption_script))

        style = load_style(style_path)
        cap = style.get("captions", {})
        chunks = chunk_words(formatted_words, max_words=cap.get("words_per_chunk", 3))

        json_path = target_out_dir / f"{input_path.stem}.transcript.json"
        srt_path = target_out_dir / f"{input_path.stem}.srt"
        ass_path = target_out_dir / f"{input_path.stem}.ass"

        detected_lang = getattr(info, "language", None) or (lang_arg or "unknown")
        lang_prob = round(float(getattr(info, "language_probability", 0.0) or 0.0), 3)
        dur_s = round(float(getattr(info, "duration", 0.0) or 0.0), 3)

        payload = {
            "input": str(input_path),
            "task": "transcribe",
            "language": detected_lang,
            "requested_language": lang_arg or "auto",
            "language_probability": lang_prob,
            "caption_script": caption_script,
            "initial_prompt": prompt_arg,
            "duration_s": dur_s,
            "model": model_size,
            "device": selected_device,
            "compute_type": compute_type,
            "fallback_reason": fallback_reason,
            "words": formatted_words,
            "raw_words": raw_words,
            "segments": seg_list,
        }
        json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        write_srt(chunks, srt_path, uppercase=cap.get("uppercase", True))
        write_ass(chunks, ass_path, style)

        return {
            "json": str(json_path),
            "srt": str(srt_path),
            "ass": str(ass_path),
            "word_count": len(formatted_words),
            "language": detected_lang,
            "language_probability": lang_prob,
            "device": selected_device,
            "compute_type": compute_type,
            "caption_script": caption_script,
            "fallback_reason": fallback_reason,
        }
    finally:
        cleanup_job_dir(tmp_job)


def main() -> None:
    parser = argparse.ArgumentParser(description="Transcribe media with word-level captions.")
    parser.add_argument("input", type=Path, help="Input video or audio file.")
    parser.add_argument("--model", default="base", help="Whisper model (tiny, base, small, medium).")
    parser.add_argument("--language", default=None, help="Optional ISO language code (auto, en, hi).")
    parser.add_argument("--device", default="auto", choices=["auto", "cpu", "cuda"])
    parser.add_argument(
        "--script",
        default="roman_hinglish",
        choices=["roman_hinglish", "devanagari_hinglish", "original"],
        help="Caption script preference.",
    )
    parser.add_argument("--prompt", default=None, help="Optional initial_prompt for Hinglish/terms.")
    parser.add_argument("--style", type=Path, default=None, help="Custom style JSON path.")
    args = parser.parse_args()

    out = transcribe_media(
        args.input,
        model_size=args.model,
        language=args.language,
        device=args.device,
        style_path=args.style,
        caption_script=args.script,
        initial_prompt=args.prompt,
    )
    print(f"Transcribed {out['word_count']} words ({out['language']}) on {out['device']} [{out['caption_script']}].")
    print(f"  JSON: {out['json']}")
    print(f"  SRT : {out['srt']}")
    print(f"  ASS : {out['ass']}")


if __name__ == "__main__":
    main()
