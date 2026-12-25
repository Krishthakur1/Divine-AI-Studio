"""Beginner-friendly local web UI for the free AI-assisted Instagram Reels Studio.

Runs entirely locally on http://127.0.0.1:7861 with Gradio.
- Never modifies or deletes original files in Raw/
- Keeps your original voice unchanged when loudness normalization is disabled
- Routes model caches to D:\\hf_cache when available to protect C:
- Uses isolated per-job directories in work/jobs/
"""

from __future__ import annotations

import difflib
import json
import math
import re
import shutil
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

import gradio as gr
from audio_mix import mix_audio
from broll_compose import SUPPORTED_TRANSITIONS, compose_broll_track
from burn_captions import render_reel
from ig_insights import (
    InstagramAPIError,
    fetch_account_insights,
    fetch_competitor,
    fetch_posts,
    fetch_profile,
    get_auth_flow_name,
    get_config,
    is_configured as ig_is_configured,
)
from inspect_media import summarize
from lipsync_2d import generate_lipsync
from media_utils import (
    AVATARS_DIR,
    BROLL_DIR,
    EXPORT_DIR,
    check_dependencies,
    check_disk_space,
    cleanup_job_dir,
    cleanup_stale_jobs,
    configure_model_caches,
    create_job_dir,
    ensure_not_raw_overwrite,
    get_duration,
    get_ffmpeg,
    get_rhubarb,
    has_audio_stream,
    has_video_stream,
    is_audio_only,
    list_fonts,
    load_style,
    run_cmd,
    validate_output_video,
)
from render_remotion import render_with_remotion
from studio_theme import STUDIO_CSS, THEME_INIT_JS, build_dashboard_html
from transcribe import (
    apply_caption_script,
    chunk_words,
    devanagari_to_roman,
    normalize_words,
    transcribe_media,
    write_ass,
)
from trim_silence import trim_silence
from voice_studio import (
    VOICE_EXPORT_DIR,
    convert_voice,
    get_voice_studio_status,
    import_voice_model,
    list_voice_models,
)

CACHE_DIR = configure_model_caches()
_JOB_LOCK = threading.Lock()

_TS_LINE_RE = re.compile(
    r"^\s*(-?\d+(?:\.\d+)?)\s*-\s*(-?\d+(?:\.\d+)?)\s*(?:\[est\])?\s*:\s*(.*)$",
    re.IGNORECASE,
)

_LANGUAGE_CHOICES = [
    ("Auto Detect", "auto"),
    ("Hindi (hi)", "hi"),
    ("English (en)", "en"),
]

_SCRIPT_CHOICES = [
    ("Roman Hinglish (Hindi in English letters + English)", "roman_hinglish"),
    ("Devanagari Hinglish (Hindi in देवनागरी + English)", "devanagari_hinglish"),
    ("Original Whisper Output", "original"),
]


def _format_health_markdown() -> str:
    rep = check_dependencies()
    lines = [
        "| Component | Status | Details |",
        "|---|---|---|",
    ]
    labels = [
        ("ffmpeg", "FFmpeg"),
        ("ffprobe", "FFprobe"),
        ("rhubarb", "Rhubarb Lip Sync"),
        ("node", "Node.js"),
        ("remotion", "Remotion Local CLI"),
        ("faster_whisper", "faster-whisper"),
        ("ctranslate2", "CTranslate2"),
        ("gradio", "Gradio"),
        ("numpy", "NumPy"),
        ("onnxruntime", "ONNX Runtime"),
        ("disk", "Disk Space"),
    ]
    for key, label in labels:
        item = rep.get(key, {})
        ok = item.get("ok", False)
        icon = "OK" if ok else ("Fallback" if key == "rhubarb" else "Missing")
        lines.append(f"| {label} | **{icon}** | `{item.get('detail', '')}` |")
    lines.append(f"| Model Cache | **OK** | `{rep.get('hf_cache', '')}` |")
    return "\n".join(lines)


def _copy_upload_to_dir(src_path: str | None, dest_dir: Path, fallback_name: str) -> Path | None:
    if not src_path:
        return None
    src = Path(src_path)
    if not src.is_file():
        raise FileNotFoundError(f"Uploaded file could not be read: {src}")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / (src.name or fallback_name)
    if dest.exists():
        dest = dest_dir / f"{dest.stem}_{abs(hash(str(src))) % 10000}{dest.suffix}"
    shutil.copy2(src, dest)
    return dest


def _list_avatar_packs() -> list[str]:
    if not AVATARS_DIR.exists():
        return ["aria_cyber"]
    packs = [
        d.name for d in sorted(AVATARS_DIR.iterdir())
        if d.is_dir() and (d / "head_neutral.png").is_file()
    ]
    if "aria_cyber" in packs:
        packs.remove("aria_cyber")
        packs.insert(0, "aria_cyber")
    return packs or ["aria_cyber"]


def _parse_edited_words(raw_json: str) -> list[dict[str, Any]]:
    if not raw_json or not raw_json.strip():
        return []
    data = json.loads(raw_json)
    if isinstance(data, dict) and "words" in data:
        words = data["words"]
    elif isinstance(data, list):
        words = data
    else:
        raise ValueError("Subtitles JSON must be a list of word objects or contain a 'words' list.")
    if not isinstance(words, list):
        raise ValueError("Subtitles 'words' field must be a list.")
    return normalize_words(words)


def _words_to_lines(words: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for w in words:
        text = str(w.get("word", "")).strip()
        if not text:
            continue
        start = float(w.get("start", 0.0))
        end = float(w.get("end", start + 0.1))
        tag = " [est]" if w.get("estimated") else ""
        lines.append(f"{start:.2f}-{end:.2f}{tag}: {text}")
    return "\n".join(lines)


def _split_tokens_across_span(
    tokens: list[str],
    span_start: float,
    span_end: float,
    estimated: bool = True,
) -> list[dict[str, Any]]:
    if not tokens:
        return []
    total_dur = max(0.06 * len(tokens), span_end - span_start)
    weights = [max(1, len(t)) for t in tokens]
    weight_sum = sum(weights)
    cursor = max(0.0, span_start)
    out: list[dict[str, Any]] = []
    for idx, (tok, w_len) in enumerate(zip(tokens, weights)):
        dur = total_dur * (w_len / weight_sum) if idx < len(tokens) - 1 else max(0.05, (span_start + total_dur) - cursor)
        end_t = cursor + max(0.05, dur)
        entry: dict[str, Any] = {
            "word": tok,
            "start": round(cursor, 3),
            "end": round(end_t, 3),
        }
        if estimated:
            entry["estimated"] = True
        out.append(entry)
        cursor = end_t
    return out


def _align_plain_text_to_words(original_words: list[dict[str, Any]], edited_text: str) -> list[dict[str, Any]]:
    """Align plain text (without timestamps) to original words without silently truncating trailing words."""
    new_tokens = [t for t in edited_text.split() if t.strip()]
    if not new_tokens:
        return []
    if not original_words:
        return _split_tokens_across_span(new_tokens, 0.0, 0.35 * len(new_tokens), estimated=True)

    orig_norm = [str(w["word"]).strip().lower().strip(".,!?;:\"'") for w in original_words]
    new_norm = [t.lower().strip(".,!?;:\"'") for t in new_tokens]
    matcher = difflib.SequenceMatcher(None, orig_norm, new_norm)

    result: list[dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for oi, nj in zip(range(i1, i2), range(j1, j2)):
                result.append({**original_words[oi], "word": new_tokens[nj]})
        elif tag == "replace":
            if (i2 - i1) == (j2 - j1):
                for oi, nj in zip(range(i1, i2), range(j1, j2)):
                    result.append({**original_words[oi], "word": new_tokens[nj]})
            else:
                span_start = float(original_words[i1]["start"])
                span_end = float(original_words[i2 - 1]["end"])
                result.extend(_split_tokens_across_span(new_tokens[j1:j2], span_start, span_end, estimated=True))
        elif tag == "insert":
            prev_end = float(original_words[i1 - 1]["end"]) if i1 > 0 else 0.0
            next_start = float(original_words[i1]["start"]) if i1 < len(original_words) else (prev_end + 0.35 * (j2 - j1))
            if next_start <= prev_end + 0.06 * (j2 - j1):
                next_start = prev_end + 0.30 * (j2 - j1)
            result.extend(_split_tokens_across_span(new_tokens[j1:j2], prev_end, next_start, estimated=True))
        elif tag == "delete":
            continue

    return normalize_words(result)


def _apply_simple_word_edits(
    original_words: list[dict[str, Any]],
    edited_text: str,
    warnings_out: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Parse edited subtitle lines while preserving timestamps, validating errors, and estimating new words."""
    if not edited_text or not edited_text.strip():
        return []

    raw_lines = edited_text.splitlines()
    parsed_items: list[dict[str, Any]] = []
    has_any_timestamp = False

    for line_no, raw_ln in enumerate(raw_lines, start=1):
        ln = raw_ln.strip()
        if not ln:
            continue

        m = _TS_LINE_RE.match(ln)
        if m:
            has_any_timestamp = True
            s_str, e_str, word_part = m.groups()
            s_val = float(s_str)
            e_val = float(e_str)
            if math.isnan(s_val) or math.isnan(e_val) or math.isinf(s_val) or math.isinf(e_val):
                raise ValueError(f"Line {line_no}: invalid timestamp number.")
            if s_val < 0 or e_val < 0:
                raise ValueError(f"Line {line_no}: negative timestamps are not allowed ({s_val:.2f}-{e_val:.2f}).")
            if e_val <= s_val:
                raise ValueError(
                    f"Line {line_no}: end time ({e_val:.2f}s) must be greater than start time ({s_val:.2f}s)."
                )
            tokens = [t for t in word_part.strip().split() if t]
            if not tokens:
                continue
            is_est = "[est]" in ln.split(":", 1)[0].lower()
            if len(tokens) == 1:
                parsed_items.append({
                    "kind": "ts",
                    "words": [{
                        "word": tokens[0],
                        "start": round(s_val, 3),
                        "end": round(e_val, 3),
                        **({"estimated": True} if is_est else {}),
                    }],
                    "start": s_val,
                    "end": e_val,
                })
            else:
                split_w = _split_tokens_across_span(tokens, s_val, e_val, estimated=True)
                parsed_items.append({
                    "kind": "ts",
                    "words": split_w,
                    "start": split_w[0]["start"],
                    "end": split_w[-1]["end"],
                })
            continue

        # Detect malformed timestamp attempts like "abc-1.2: word" or "1.2-xyz: word"
        if ":" in ln:
            left = ln.split(":", 1)[0].strip()
            if "-" in left and len(left) <= 32:
                raise ValueError(
                    f"Line {line_no}: malformed timestamp '{left}'. "
                    "Use 'start-end: word' (e.g. '0.45-0.80: hello') or plain words without ':'."
                )

        tokens = [t for t in ln.split() if t]
        if tokens:
            parsed_items.append({"kind": "plain", "tokens": tokens})

    if not parsed_items:
        return []

    if not has_any_timestamp:
        aligned = _align_plain_text_to_words(original_words, edited_text)
        return normalize_words(aligned, warnings_out=warnings_out)

    # Resolve any plain-text lines inserted between/before/after timestamped lines
    final_words: list[dict[str, Any]] = []
    for idx, item in enumerate(parsed_items):
        if item["kind"] == "ts":
            final_words.extend(item["words"])
            continue

        tokens = item["tokens"]
        prev_end = final_words[-1]["end"] if final_words else None
        next_start = None
        for nxt in parsed_items[idx + 1:]:
            if nxt["kind"] == "ts":
                next_start = nxt["start"]
                break

        if prev_end is not None and next_start is not None:
            if next_start > prev_end + 0.06 * len(tokens):
                final_words.extend(_split_tokens_across_span(tokens, prev_end, next_start, estimated=True))
            else:
                span_start = prev_end + 0.01
                span_end = span_start + 0.28 * len(tokens)
                final_words.extend(_split_tokens_across_span(tokens, span_start, span_end, estimated=True))
        elif prev_end is not None:
            span_start = prev_end + 0.02
            span_end = span_start + 0.32 * len(tokens)
            final_words.extend(_split_tokens_across_span(tokens, span_start, span_end, estimated=True))
        elif next_start is not None:
            span_end = max(0.06 * len(tokens), next_start)
            span_start = max(0.0, span_end - 0.32 * len(tokens))
            final_words.extend(_split_tokens_across_span(tokens, span_start, span_end, estimated=True))
        else:
            final_words.extend(_split_tokens_across_span(tokens, 0.0, 0.32 * len(tokens), estimated=True))

    return normalize_words(final_words, warnings_out=warnings_out)


def _format_voice_studio_status() -> str:
    st = get_voice_studio_status()
    env_badge = "READY" if st["env_ready"] else "SETUP REQUIRED"
    models = st["models"]
    model_str = ", ".join(f"{m['display_name']} (`{m['id']}`)" for m in models) if models else "None installed"
    return (
        f"**Isolated RVC Environment (`.venv_rvc`):** `{env_badge}` — {st['env_detail']}\n\n"
        f"**Installed Voice Models (`assets/voice_models/`):** {model_str}"
    )


def _voice_model_choices() -> list[tuple[str, str]]:
    models = list_voice_models()
    if not models:
        return [("No RVC v2 models installed (import below)", "")]
    return [(f"{m['display_name']} ({m['id']})", m["id"]) for m in models]


def step_import_voice_model(model_name: str, pth_file: str | None, index_file: str | None, license_note: str):
    try:
        if not pth_file:
            return gr.update(), _format_voice_studio_status(), "Error: Select a .pth RVC v2 model file first."
        info = import_voice_model(
            model_name=model_name,
            pth_path=pth_file,
            index_path=index_file,
            license_note=license_note,
        )
        choices = _voice_model_choices()
        return (
            gr.update(choices=choices, value=info["id"]),
            _format_voice_studio_status(),
            f"Imported voice model '{info['display_name']}' (`{info['id']}`).",
        )
    except Exception as exc:
        return gr.update(), _format_voice_studio_status(), f"Model import failed: {exc}"


def step_convert_voice(
    raw_audio_path: str | None,
    model_id: str,
    pitch_shift: int,
    f0_method: str,
    index_rate: float,
    protect: float,
    device: str,
    progress=gr.Progress(track_tqdm=False),
):
    if not _JOB_LOCK.acquire(blocking=False):
        return None, None, "Another job is already running. Please wait for it to finish."
    try:
        if not raw_audio_path or not Path(raw_audio_path).is_file():
            return None, None, "Please upload or record your original voice audio first."
        if not model_id:
            return None, None, (
                "No RVC v2 voice model selected. Import a licensed mature Indian female RVC v2 .pth model "
                "below (see VOICE_STUDIO_SETUP.md)."
            )
        progress(0.15, desc="Preparing original voice...")
        cleanup_stale_jobs("ui_voice_", max_age_hours=24.0)
        v_job = create_job_dir("ui_voice")
        staged_in = _copy_upload_to_dir(raw_audio_path, v_job / "in", "original_voice.wav")
        if not staged_in:
            return None, None, "Error: Could not stage input audio."

        out_wav = v_job / f"{staged_in.stem}_converted.wav"
        progress(0.45, desc="Running AI voice conversion (RVC v2)...")
        res = convert_voice(
            staged_in,
            out_wav,
            model_id=model_id,
            pitch_shift=int(pitch_shift),
            f0_method=f0_method,
            index_rate=float(index_rate),
            protect=float(protect),
            device=device,
        )
        progress(1.0, desc="Done!")
        return (
            str(out_wav),
            str(out_wav),
            f"Converted successfully ({res['duration_s']}s) using {res['model']} (pitch={res['pitch_shift']:+d}, f0={res['f0_method']}).",
        )
    except Exception as exc:
        return None, None, f"Voice conversion error:\n{exc}"
    finally:
        _JOB_LOCK.release()


def step_export_converted_voice(converted_path: str | None):
    try:
        if not converted_path or not Path(converted_path).is_file():
            return "Convert a voice recording first before exporting."
        VOICE_EXPORT_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = VOICE_EXPORT_DIR / f"converted_voice_{stamp}.wav"
        ensure_not_raw_overwrite(dest)
        shutil.copy2(converted_path, dest)
        return f"Exported converted audio -> {dest}"
    except Exception as exc:
        return f"Export failed: {exc}"


def step_send_voice_to_reel(converted_path: str | None):
    if not converted_path or not Path(converted_path).is_file():
        return gr.update(), gr.update(), "Convert a voice recording first before sending to the Reel editor."
    return (
        str(converted_path),
        str(converted_path),
        "Converted female voice loaded into Reel Editor! Lip-sync will regenerate from this voice on render. "
        "Note: If you have not transcribed yet, run Step 1 or verify captions in Tab 2.",
    )


def _ig_connection_markdown() -> str:
    if not ig_is_configured():
        return (
            "### Instagram Insights — Disconnected\n"
            "Your offline video editing studio works 100% without Instagram connected.\n\n"
            "**To connect your Creator/Business account:**\n"
            "1. Copy `.env.example` to `.env` in the project root.\n"
            "2. Follow `INSTAGRAM_SETUP.md` to generate an Instagram Login (`graph.instagram.com/v22.0`) "
            "or Facebook Login (`graph.facebook.com/v22.0`) token with `instagram_business_basic` and "
            "`instagram_business_manage_insights`.\n"
            "3. Paste your token into `IG_ACCESS_TOKEN=` in `.env` and click **Refresh Insights**."
        )
    try:
        _, _, _, api_base = get_config()
        flow = get_auth_flow_name(api_base)
        return f"**Status:** Connected (`{flow}`, `{api_base}`) — tokens stay local in `.env` and are never logged."
    except Exception as exc:
        return f"**Status:** Configuration issue — {exc}"


def step_load_ig_insights(post_limit: int):
    if not ig_is_configured():
        return _ig_connection_markdown(), "Not connected. See setup instructions above.", []
    try:
        profile = fetch_profile()
        acct = fetch_account_insights(period="day")
        posts = fetch_posts(limit=int(post_limit), include_insights=True)

        def _mv(v):
            return "Unavailable" if v is None else f"{v:,}"

        summary = (
            f"### @{profile.get('username', 'unknown')} ({profile.get('account_type', 'Unknown')})\n"
            f"- **Followers:** {_mv(profile.get('followers_count'))} | "
            f"**Following:** {_mv(profile.get('follows_count'))} | "
            f"**Media Count:** {_mv(profile.get('media_count'))}\n"
            f"- **Account Insights (Day):** Reach: `{_mv(acct.get('reach'))}` · "
            f"Profile Views: `{_mv(acct.get('profile_views'))}`"
        )
        rows = []
        for p in posts:
            ins = p.get("insights") or {}
            cap = (p.get("caption") or "").replace("\n", " ")[:48]
            rows.append([
                p.get("media_product_type") or p.get("media_type") or "N/A",
                _mv(ins.get("views")),
                _mv(ins.get("reach")),
                _mv(p.get("like_count")),
                _mv(p.get("comments_count")),
                _mv(ins.get("saved")),
                _mv(ins.get("shares")),
                f"{p['engagement_rate_pct']}%" if p.get("engagement_rate_pct") is not None else "Unavailable",
                cap,
            ])
        return _ig_connection_markdown(), summary, rows
    except InstagramAPIError as exc:
        hint = ""
        if exc.is_token_error:
            hint = " (Token expired or invalid — refresh or regenerate in Meta Developer Portal.)"
        elif exc.is_rate_limit:
            hint = " (Meta API rate limit reached — wait before retrying.)"
        elif exc.is_permission_error:
            hint = " (Ensure Creator/Business account and required insights permissions.)"
        return _ig_connection_markdown(), f"Instagram API Error: {exc}{hint}", []
    except Exception as exc:
        return _ig_connection_markdown(), f"Unexpected error: {exc}", []


def step_lookup_ig_competitor(handle: str, limit: int):
    if not ig_is_configured():
        return "Connect Instagram in `.env` first to use Competitor Discovery.", []
    try:
        bd = fetch_competitor(handle, limit=int(limit))
        posts = bd.get("media", {}).get("data", [])
        summary = (
            f"@{bd.get('username', handle)} · Followers: `{bd.get('followers_count', 'Unavailable')}` · "
            f"Posts: `{bd.get('media_count', 'Unavailable')}`"
        )
        rows = [
            [
                p.get("media_product_type") or p.get("media_type") or "N/A",
                p.get("like_count") if p.get("like_count") is not None else "Unavailable",
                p.get("comments_count") if p.get("comments_count") is not None else "Unavailable",
                (p.get("caption") or "").replace("\n", " ")[:60],
            ]
            for p in posts
        ]
        return summary, rows
    except Exception as exc:
        return f"Competitor lookup error: {exc}", []


def step_switch_caption_script(
    transcript_json_str: str,
    caption_script: str,
    current_edited_subs: str = "",
):
    """Switch between Roman Hinglish, Devanagari Hinglish, and Original Whisper text while preserving timestamps."""
    try:
        if not transcript_json_str or transcript_json_str.strip() in {"", "[]", "{}"}:
            return gr.update(), "Run Step 1 (Trim Silence & Generate Subtitles) first."
        data = json.loads(transcript_json_str)
        raw_words = data.get("raw_words") or data.get("words") or []
        if not raw_words:
            return "", "Transcript is empty (0 words)."

        # Check if user manually edited the subtitle box
        stored_lines = _words_to_lines(normalize_words(data.get("words") or []))
        user_modified = bool(current_edited_subs.strip()) and current_edited_subs.strip() != stored_lines.strip()

        if user_modified and caption_script == "roman_hinglish":
            edit_warnings: list[str] = []
            parsed_user = _apply_simple_word_edits(raw_words, current_edited_subs, warnings_out=edit_warnings)
            converted = [
                {**w, "word": devanagari_to_roman(str(w.get("word", "")))}
                for w in parsed_user
            ]
            note = "Converted your edited subtitles to Roman Hinglish (manual edits & timestamps preserved)."
            if edit_warnings:
                note += " " + " ".join(edit_warnings)
            return _words_to_lines(converted), note

        converted = normalize_words(apply_caption_script(raw_words, caption_script=caption_script))
        note = f"Switched subtitle preview to '{caption_script}' ({len(converted)} words, timestamps preserved)."
        if user_modified:
            note += " Note: reset to Whisper tokens to restore original Devanagari/raw script."
        return _words_to_lines(converted), note
    except Exception as exc:
        return gr.update(), f"Could not switch caption script: {exc}"


def step_prepare_and_transcribe(
    media_file: str | None,
    do_trim: bool,
    noise_db: float,
    min_silence: float,
    padding_s: float,
    whisper_model: str,
    language: str,
    caption_script: str,
    initial_prompt: str,
    progress=gr.Progress(track_tqdm=False),
):
    if not _JOB_LOCK.acquire(blocking=False):
        return gr.update(), gr.update(), gr.update(), gr.update(), "Another job is already running. Please wait for it to finish."

    try:
        cleanup_stale_jobs("ui_prep_", max_age_hours=24.0)
        if not media_file:
            return None, None, "", "[]", "Please upload a voice note (.mp3/.m4a/.wav/.ogg) or video (.mp4/.mov) first."

        ok, disk_msg = check_disk_space(min_free_gb=0.6)
        if not ok:
            return None, None, "", "[]", f"Error: {disk_msg}"

        progress(0.1, desc="Staging input media...")
        job_dir = create_job_dir("ui_prep")
        staged = _copy_upload_to_dir(media_file, job_dir / "input", "input_media")
        if not staged:
            return None, None, "", "[]", "Error: Could not stage uploaded file."

        audio_ok = has_audio_stream(staged)
        if not audio_ok:
            return None, None, "", "[]", (
                "Error: The uploaded file has no audio track to trim or transcribe. "
                "Please upload a file with speech/audio."
            )

        info = summarize(staged)
        logs = [
            f"Job folder: {job_dir.name} (originals in Raw/ untouched)",
            f"Loaded: {staged.name} ({info['duration_s']}s, audio-only={is_audio_only(staged)})",
        ]

        active_media = staged
        if do_trim:
            progress(0.3, desc="Trimming dead-air silences...")
            ext = ".wav" if is_audio_only(staged) else ".mp4"
            trimmed_out = job_dir / f"trimmed{ext}"
            rep = trim_silence(
                staged,
                trimmed_out,
                noise_db=float(noise_db),
                min_silence=float(min_silence),
                padding=float(padding_s),
                preset_name="draft",
                edl_path=job_dir / "trim.edl.json",
            )
            active_media = trimmed_out
            logs.append(
                f"Silence trimmed: {rep['original_duration_s']}s -> {rep['kept_duration_s']}s "
                f"(removed {rep['removed_duration_s']}s, EDL saved)."
            )
        else:
            logs.append("Silence trimming skipped (original timing preserved).")

        progress(0.55, desc=f"Transcribing with faster-whisper ({whisper_model})...")
        lang_val = None if (not language or language == "auto") else language
        logs.append(
            f"Transcribing with faster-whisper (model={whisper_model}, task=transcribe, "
            f"lang={language or 'auto'}, script={caption_script}, cache={CACHE_DIR})..."
        )
        tr = transcribe_media(
            active_media,
            model_size=whisper_model,
            language=lang_val,
            caption_script=caption_script,
            initial_prompt=initial_prompt,
            output_dir=job_dir,
        )
        if tr.get("fallback_reason"):
            logs.append(f"Note: {tr['fallback_reason']}")

        tr_data = json.loads(Path(tr["json"]).read_text(encoding="utf-8"))
        words = tr_data.get("words", [])
        if not words:
            logs.append("Warning: No speech was detected in this recording. You can still type captions manually in Tab 2.")
        else:
            est_count = sum(1 for w in words if w.get("estimated"))
            est_note = f" ({est_count} estimated)" if est_count else ""
            logs.append(
                f"Transcribed {len(words)} words{est_note} "
                f"(detected={tr['language']}, prob={tr['language_probability']}) on {tr['device']} ({tr['compute_type']})."
            )

        progress(1.0, desc="Done!")
        return (
            str(active_media),
            str(active_media),
            _words_to_lines(words),
            json.dumps(tr_data, ensure_ascii=False),
            "\n".join(logs),
        )
    except Exception as exc:
        return None, None, "", "[]", f"Error during prepare/transcribe:\n{exc}\n\n{traceback.format_exc()[-800:]}"
    finally:
        _JOB_LOCK.release()


def step_preview_audio_mix(
    prepared_media_path: str | None,
    music_upload: str | None,
    music_volume: float,
    enable_ducking: bool,
    ducking_intensity: float,
    fade_in_s: float,
    fade_out_s: float,
    sfx_upload: str | None,
    sfx_volume: float,
    keep_voice_raw: bool,
):
    """Generate a quick audio mix preview without rendering video."""
    if not _JOB_LOCK.acquire(blocking=False):
        return None, "Another job is already running. Please wait for it to finish."
    try:
        if not prepared_media_path or not Path(prepared_media_path).is_file():
            return None, "Run Step 1 first so we have your prepared voice audio."
        voice_src = Path(prepared_media_path)
        cleanup_stale_jobs("ui_mix_", max_age_hours=6.0)
        mix_job = create_job_dir("ui_mix")
        music_path = _copy_upload_to_dir(music_upload, mix_job / "music", "bgm.mp3") if music_upload else None
        sfx_path = _copy_upload_to_dir(sfx_upload, mix_job / "sfx", "sfx.wav") if sfx_upload else None
        sfx_events = [{"path": str(sfx_path), "time": 0.5, "volume": float(sfx_volume)}] if sfx_path else []
        warnings: list[str] = []
        out_wav = mix_job / "preview_mix.wav"
        mix_audio(
            voice_src,
            out_wav,
            music_path=music_path,
            music_volume=float(music_volume),
            ducking=bool(enable_ducking),
            ducking_intensity=float(ducking_intensity),
            sfx_events=sfx_events,
            normalize_lufs=None if keep_voice_raw else -14.0,
            fade_in_s=float(fade_in_s),
            fade_out_s=float(fade_out_s),
            warnings_out=warnings,
        )
        msg = f"Audio preview ready ({get_duration(out_wav):.2f}s)."
        if warnings:
            msg += " Warnings: " + " | ".join(warnings)
        return str(out_wav), msg
    except Exception as exc:
        return None, f"Audio preview failed: {exc}"
    finally:
        _JOB_LOCK.release()


def step_render_reel(
    prepared_media_path: str | None,
    edited_subtitles_text: str,
    transcript_json_str: str,
    mode: str,
    avatar_pack: str,
    avatar_video_upload: str | None,
    broll_uploads: list[str] | None,
    shot_duration: float,
    transition_name: str,
    cinematic_zoom: bool,
    bg_mode: str,
    music_upload: str | None,
    music_volume: float,
    enable_ducking: bool,
    ducking_intensity: float,
    fade_in_s: float,
    fade_out_s: float,
    sfx_upload: str | None,
    sfx_volume: float,
    keep_voice_raw: bool,
    hook_title: str,
    font_name: str,
    font_size: int,
    caption_animation: str,
    accent_color: str,
    text_color: str,
    words_per_chunk: int,
    uppercase: bool,
    show_progress: bool,
    show_safe_zones: bool,
    render_engine: str,
    output_name: str,
    progress=gr.Progress(track_tqdm=False),
):
    if not _JOB_LOCK.acquire(blocking=False):
        return None, "Another render or transcription job is already running. Please wait for it to finish."

    render_job_dir: Path | None = None
    try:
        if not prepared_media_path or not Path(prepared_media_path).is_file():
            return None, "Please run Step 1 (Trim Silence & Generate Subtitles) first."

        ok, disk_msg = check_disk_space(min_free_gb=0.6)
        if not ok:
            return None, f"Error: {disk_msg}"

        voice_src = Path(prepared_media_path)
        if not has_audio_stream(voice_src):
            return None, "Error: Prepared media has no audio stream."

        duration_s = get_duration(voice_src)
        if duration_s <= 0:
            return None, f"Error: Prepared media has invalid duration ({duration_s}s)."

        render_job_dir = create_job_dir("ui_render")
        progress(0.05, desc="Validating subtitles and inputs...")
        logs = [
            f"Render job: {render_job_dir.name} | Duration: {duration_s:.2f}s",
            f"Visual Mode: {mode} | Engine: {render_engine}",
        ]

        orig_words: list[dict[str, Any]] = []
        if transcript_json_str and transcript_json_str.strip() not in {"", "[]", "{}"}:
            orig_words = _parse_edited_words(transcript_json_str)

        edit_warnings: list[str] = []
        words = _apply_simple_word_edits(orig_words, edited_subtitles_text, warnings_out=edit_warnings)
        est_count = sum(1 for w in words if w.get("estimated"))
        logs.append(
            f"Captions ready: {len(words)} words"
            + (f" ({est_count} with estimated timestamps)" if est_count else " (all timestamps verified)")
        )
        for ew in edit_warnings:
            logs.append(f"Subtitle note: {ew}")

        tr_file_path = render_job_dir / "edited_transcript.json"
        tr_file_path.write_text(json.dumps({"words": words}, indent=2, ensure_ascii=False), encoding="utf-8")

        visual_bed: Path | None = None
        avatar_dir: Path | None = None
        lip_sync_data: dict[str, Any] | None = None
        cut_times: list[float] = []

        if mode == "Original Video (with cuts/zooms)":
            if is_audio_only(voice_src) or not has_video_stream(voice_src):
                return None, (
                    "Error: Your input is audio-only. Choose '2D Anime Avatar (Local Lip-Sync)', "
                    "'B-Roll / Images Only', or upload an AI Avatar video in Tab 3."
                )
            visual_bed = voice_src
        elif mode == "AI Avatar Video (from Colab/MuseTalk/SadTalker)":
            if not avatar_video_upload:
                return None, "Error: Upload your lip-synced AI Avatar .mp4 from Google Colab in Tab 3."
            visual_bed = _copy_upload_to_dir(avatar_video_upload, render_job_dir / "avatar_vid", "avatar.mp4")
            if not visual_bed or not has_video_stream(visual_bed):
                return None, "Error: Uploaded AI Avatar file has no valid video stream."
            logs.append(f"Using AI avatar video: {visual_bed.name}")
        else:
            broll_paths: list[Path] = []
            if broll_uploads:
                for p in broll_uploads:
                    cp = _copy_upload_to_dir(p, render_job_dir / "broll", Path(p).name)
                    if cp:
                        broll_paths.append(cp)
            elif BROLL_DIR.exists():
                broll_paths = [
                    f for f in sorted(BROLL_DIR.iterdir())
                    if f.is_file() and f.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm", ".png", ".jpg", ".jpeg", ".webp"}
                ]

            if broll_paths:
                progress(0.25, desc="Composing B-roll visual track...")
                logs.append(f"Composing B-roll bed from {len(broll_paths)} asset(s) ({transition_name}, zoom={cinematic_zoom})...")
                visual_bed, cut_times = compose_broll_track(
                    broll_paths,
                    total_duration_s=duration_s,
                    output_path=render_job_dir / "broll_bed.mp4",
                    shot_duration_s=float(shot_duration),
                    transition=transition_name,
                    cinematic_zoom=bool(cinematic_zoom),
                    bg_mode=bg_mode,
                    preset_name="draft",
                )
                logs.append(f"B-roll cuts at: {cut_times}")

            if mode == "2D Anime Avatar (Local Lip-Sync)":
                progress(0.4, desc="Generating 2D anime lip-sync...")
                avatar_dir = AVATARS_DIR / avatar_pack
                if not (avatar_dir / "head_neutral.png").is_file():
                    return None, f"Error: Avatar pack '{avatar_pack}' missing head_neutral.png in assets/avatars/."
                dialog_text = " ".join(w["word"] for w in words) if words else None
                ls_json = generate_lipsync(
                    voice_src,
                    render_job_dir / "lipsync.json",
                    transcript_path=tr_file_path,
                    dialog_text=dialog_text,
                )
                lip_sync_data = json.loads(ls_json.read_text(encoding="utf-8"))
                logs.append(
                    f"Lip-sync: {lip_sync_data.get('engine_description', lip_sync_data['engine'])} "
                    f"({len(lip_sync_data['mouthCues'])} mouth cues, {len(lip_sync_data['blinks'])} blinks)."
                )
                if lip_sync_data.get("fallback_reason"):
                    logs.append(f"Lip-sync note: {lip_sync_data['fallback_reason']}")

        progress(0.55, desc="Mixing audio...")
        music_path = _copy_upload_to_dir(music_upload, render_job_dir / "music", "bgm.mp3") if music_upload else None
        sfx_path = _copy_upload_to_dir(sfx_upload, render_job_dir / "sfx", "sfx.wav") if sfx_upload else None
        sfx_events = [{"path": str(sfx_path), "time": t, "volume": float(sfx_volume)} for t in cut_times] if sfx_path else []
        if sfx_path and not sfx_events and hook_title.strip():
            sfx_events = [{"path": str(sfx_path), "time": 0.05, "volume": float(sfx_volume)}]

        audio_warnings: list[str] = []
        mixed_audio = render_job_dir / "mixed_voice.wav"
        mix_audio(
            voice_src,
            mixed_audio,
            music_path=music_path,
            music_volume=float(music_volume),
            ducking=bool(enable_ducking),
            ducking_intensity=float(ducking_intensity),
            sfx_events=sfx_events,
            normalize_lufs=None if keep_voice_raw else -14.0,
            fade_in_s=float(fade_in_s),
            fade_out_s=float(fade_out_s),
            warnings_out=audio_warnings,
        )
        for w in audio_warnings:
            logs.append(f"Audio warning: {w}")

        voice_state = (
            "Voice loudness normalization skipped (48 kHz resample"
            + (" + limiter on mix)" if (music_path or sfx_events) else ")")
            if keep_voice_raw
            else "Loudness normalized (-14 LUFS)"
        )
        mix_state = (
            f"Final mix (voice + {'BGM' if music_path else 'no BGM'} + {len(sfx_events)} SFX)"
            if (music_path or sfx_events)
            else voice_state
        )
        logs.append(f"Audio ready: {voice_state} -> {mix_state}")

        safe_stem = "".join(c if c.isalnum() or c in "-_" else "_" for c in (output_name.strip() or "reel")).strip("_") or "reel"
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_mp4 = (EXPORT_DIR / f"{safe_stem}_{stamp}.mp4").resolve()
        ensure_not_raw_overwrite(out_mp4)

        use_remotion = (
            render_engine.startswith("Remotion")
            or lip_sync_data is not None
        )
        if not render_engine.startswith("Remotion") and lip_sync_data is not None:
            logs.append("Note: 2D Anime Avatar requires Remotion; automatically using Remotion engine.")

        if use_remotion:
            progress(0.7, desc="Rendering 1080x1920 MP4 with Remotion...")
            logs.append("Rendering 1080x1920 MP4 via Remotion...")
            render_with_remotion(
                output_path=out_mp4,
                audio_path=mixed_audio,
                words=words,
                title=hook_title,
                video_bg_path=visual_bed,
                avatar_dir=avatar_dir,
                lip_sync_data=lip_sync_data,
                font_name=font_name,
                font_size=int(font_size),
                accent_color=accent_color,
                text_color=text_color,
                caption_animation=caption_animation,
                words_per_chunk=int(words_per_chunk),
                uppercase=bool(uppercase),
                show_progress_bar=bool(show_progress),
                show_safe_zones=bool(show_safe_zones),
            )
        else:
            if visual_bed is None:
                return None, "Error: Choose a visual source (Original Video, B-Roll/Images, or 2D Anime Avatar)."
            progress(0.7, desc="Rendering 1080x1920 MP4 with FFmpeg NVENC...")
            style = load_style()
            style["captions"]["font_family"] = font_name
            style["captions"]["font_size"] = int(font_size)
            style["captions"]["primary_color"] = text_color
            style["captions"]["highlight_color"] = accent_color
            style["captions"]["uppercase"] = bool(uppercase)
            style["captions"]["words_per_chunk"] = int(words_per_chunk)

            chunks = chunk_words(words, max_words=int(words_per_chunk)) if words else []
            ass_path = render_job_dir / "reel.ass"
            if chunks:
                write_ass(chunks, ass_path, style)
            muxed = render_job_dir / "muxed_for_ffmpeg.mp4"
            run_cmd([
                get_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(visual_bed), "-i", str(mixed_audio),
                "-map", "0:v", "-map", "1:a", "-shortest",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", str(muxed),
            ])
            logs.append("Rendering 1080x1920 MP4 via FFmpeg NVENC...")
            render_reel(
                muxed,
                out_mp4,
                ass_path=ass_path if chunks else None,
                bg_mode=bg_mode,
                preset_name="reel_nvenc",
                normalize_audio=False,
            )

        progress(0.95, desc="Verifying exported MP4...")
        validate_output_video(out_mp4, require_instagram_spec=True)
        out_info = summarize(out_mp4, loudness=True)
        logs.append(f"DONE! Verified & saved: {out_mp4}")
        logs.append(
            f"Spec: {out_info['video']['width']}x{out_info['video']['height']} @ {out_info['video']['fps']} fps | "
            f"{out_info['duration_s']}s | {out_info['size_mb']} MB"
        )
        progress(1.0, desc="Complete!")
        return str(out_mp4), "\n".join(logs)
    except Exception as exc:
        return None, f"Render failed:\n{exc}\n\n{traceback.format_exc()[-1000:]}"
    finally:
        cleanup_job_dir(render_job_dir)
        _JOB_LOCK.release()


def step_new_project():
    return (
        None,
        None,
        "",
        "[]",
        "New project started. Upload your voice note or video in Tab 1.",
        None,
        "",
        build_dashboard_html(processing_status="New Project Ready"),
        gr.Tabs(selected="input"),
    )


def build_ui() -> gr.Blocks:
    with gr.Blocks(title="AI Instagram Reels Studio — Cyberpunk Edition") as demo:
        gr.HTML(f"<style>{STUDIO_CSS}</style>")
        demo.load(fn=None, js=THEME_INIT_JS)

        with gr.Row(elem_classes=["studio-topbar"]):
            gr.HTML(
                "<div class='studio-brand'>"
                "<div class='studio-logo-badge'>AI</div>"
                "<div>"
                "<div class='studio-title'>AI INSTAGRAM REELS STUDIO</div>"
                "<div class='studio-subtitle'>1080×1920 Vertical · 100% Local · Raw/ Protected · Model Cache: "
                f"{CACHE_DIR}</div>"
                "</div></div>"
            )
            theme_toggle_btn = gr.Button("Toggle Dark / Light Theme", size="sm", elem_classes=["secondary"])

        theme_toggle_btn.click(
            fn=None,
            js="() => window.__toggleCyberTheme ? window.__toggleCyberTheme() : 'Toggle Dark / Light Theme'",
        )

        prepared_state = gr.State(value=None)
        transcript_json_state = gr.State(value="[]")

        with gr.Tabs(selected="home") as main_tabs:
            with gr.Tab("Home Dashboard", id="home"):
                dashboard_html = gr.HTML(build_dashboard_html())
                with gr.Row():
                    new_proj_btn = gr.Button("+ New Project", variant="primary")
                    nav_input_btn = gr.Button("1. Input & Silence Trim")
                    nav_voice_btn = gr.Button("4. AI Voice Studio")
                    nav_render_btn = gr.Button("5. Render & Export")
                    nav_insights_btn = gr.Button("6. Instagram Insights")
                    refresh_dash_btn = gr.Button("Refresh Status", size="sm")

            with gr.Tab("1. Input & Trim", id="input"):
                media_in = gr.File(
                    label="Upload Raw Voice Note (.mp3, .m4a, .wav, .ogg) or Video (.mp4, .mov)",
                    type="filepath",
                )
                with gr.Row():
                    do_trim = gr.Checkbox(value=True, label="Remove dead-air silences (keeps speech pitch & speed unchanged)")
                    noise_db = gr.Slider(-55, -20, value=-35, step=1, label="Silence threshold (dB)")
                    min_silence = gr.Slider(0.2, 1.5, value=0.45, step=0.05, label="Min silence length (s)")
                    padding_s = gr.Slider(0.02, 0.25, value=0.08, step=0.01, label="Word padding (s)")
                with gr.Row():
                    whisper_model = gr.Dropdown(
                        ["tiny", "base", "small", "medium"],
                        value="base",
                        label="Whisper Model ('base' recommended for 8 GB RAM / 4 GB VRAM)",
                    )
                    language = gr.Dropdown(
                        _LANGUAGE_CHOICES,
                        value="auto",
                        label="Spoken Language (never translates speech)",
                    )
                    caption_script = gr.Dropdown(
                        _SCRIPT_CHOICES,
                        value="roman_hinglish",
                        label="Hinglish Caption Script",
                    )
                initial_prompt = gr.Textbox(
                    label="Optional Whisper Hint Prompt (custom names, Hinglish terms, brand words)",
                    placeholder="Leave blank for automatic Hinglish hint prompt...",
                    lines=1,
                )
                prep_btn = gr.Button("Step 1: Trim Silence & Generate Subtitles", variant="primary")
                prep_audio_preview = gr.Audio(label="Prepared Audio Preview (listen to verify silence trim)", type="filepath", interactive=False)
                prep_log = gr.Textbox(label="Status Log", lines=7, interactive=False)

            with gr.Tab("2. Subtitles & Style", id="subtitles"):
                with gr.Row():
                    script_switch = gr.Dropdown(
                        _SCRIPT_CHOICES,
                        value="roman_hinglish",
                        label="Convert Current Transcript Script (preserves timestamps)",
                    )
                    switch_script_btn = gr.Button("Apply Script to Subtitles", size="sm")
                script_status = gr.Markdown("")
                edited_subs = gr.Textbox(
                    label="Editable Subtitles (keep 'start-end: word' format; '[est]' marks estimated timestamps)",
                    lines=11,
                    placeholder="Run Step 1 first...",
                )
                with gr.Row():
                    hook_title = gr.Textbox(label="Hook Title Overlay (optional, top safe zone, Remotion only)", placeholder="e.g. STOP DOING THIS")
                    font_name = gr.Dropdown(list_fonts(), value="Arial Black", allow_custom_value=True, label="Font")
                    font_size = gr.Slider(44, 110, value=74, step=2, label="Caption Font Size")
                with gr.Row():
                    caption_animation = gr.Dropdown(["pop", "bounce", "highlight", "fade"], value="pop", label="Caption Animation (Remotion)")
                    accent_color = gr.ColorPicker(value="#FFD400", label="Active Word Color")
                    text_color = gr.ColorPicker(value="#FFFFFF", label="Caption Text Color")
                with gr.Row():
                    words_per_chunk = gr.Slider(1, 6, value=3, step=1, label="Words per Caption Line")
                    uppercase = gr.Checkbox(value=True, label="UPPERCASE Captions")
                    show_progress = gr.Checkbox(value=True, label="Progress Bar (Remotion)")
                    show_safe_zones = gr.Checkbox(value=False, label="Preview Instagram Safe Zone Box (Remotion)")

            with gr.Tab("3. Avatar, B-Roll & Audio", id="media"):
                mode = gr.Radio(
                    [
                        "2D Anime Avatar (Local Lip-Sync)",
                        "B-Roll / Images Only",
                        "AI Avatar Video (from Colab/MuseTalk/SadTalker)",
                        "Original Video (with cuts/zooms)",
                    ],
                    value="2D Anime Avatar (Local Lip-Sync)",
                    label="Visual Mode",
                )
                with gr.Row():
                    avatar_pack = gr.Dropdown(_list_avatar_packs(), value=_list_avatar_packs()[0], label="Anime Avatar Pack (assets/avatars/)")
                    avatar_video_up = gr.File(label="Optional: Lip-Synced AI Avatar .mp4 (from Free Colab Notebook)", type="filepath")
                with gr.Row():
                    broll_up = gr.File(label="Optional B-Roll Videos/Images (leave empty to auto-use assets/broll/)", file_count="multiple", type="filepath")
                    shot_duration = gr.Slider(1.5, 8.0, value=3.5, step=0.5, label="Shot Cut Length (s)")
                    transition_name = gr.Dropdown(SUPPORTED_TRANSITIONS + ["none"], value="fade", label="Transition")
                    cinematic_zoom = gr.Checkbox(value=True, label="Cinematic Zoom In/Out")
                    bg_mode = gr.Radio(["crop", "blur"], value="crop", label="9:16 Fit Mode")
                with gr.Row():
                    music_up = gr.File(label="Background Music (optional .mp3/.wav)", type="filepath")
                    music_vol = gr.Slider(0.0, 0.5, value=0.14, step=0.02, label="Music Volume")
                    ducking = gr.Checkbox(value=True, label="Auto-Duck Music Under Voice")
                    ducking_intensity = gr.Slider(0.1, 1.0, value=0.65, step=0.05, label="Ducking Intensity")
                with gr.Row():
                    fade_in_s = gr.Slider(0.0, 3.0, value=0.4, step=0.1, label="BGM Fade-In (s)")
                    fade_out_s = gr.Slider(0.0, 4.0, value=1.5, step=0.1, label="BGM Fade-Out (s)")
                    sfx_up = gr.File(label="Transition SFX (optional whoosh/pop .wav/.mp3)", type="filepath")
                    sfx_vol = gr.Slider(0.0, 1.0, value=0.55, step=0.05, label="SFX Volume")
                    keep_voice_raw = gr.Checkbox(
                        value=True,
                        label="Skip Voice Loudness Normalization (resampling/limiter still apply when mixing BGM/SFX)",
                    )
                with gr.Row():
                    mix_preview_btn = gr.Button("Preview Audio Mix", size="sm")
                    mix_preview_status = gr.Markdown("")
                mix_preview_audio = gr.Audio(label="Mixed Audio Preview", type="filepath", interactive=False)

            with gr.Tab("4. AI Voice Studio", id="voice"):
                gr.Markdown(
                    "### Genuine AI Voice Conversion (RVC v2)\n"
                    "Converts your recorded male voice into a mature female voice while preserving your speech, "
                    "timing, and delivery. Your original recording is never overwritten."
                )
                vs_status_md = gr.Markdown(_format_voice_studio_status())
                vs_refresh_btn = gr.Button("Refresh Voice Studio Status", size="sm")

                with gr.Row():
                    vs_input_audio = gr.Audio(
                        label="1. Record or Upload Original Male Voice (.wav/.mp3/.m4a)",
                        sources=["upload", "microphone"],
                        type="filepath",
                    )
                    vs_converted_audio = gr.Audio(
                        label="2. Converted Mature Female Voice Preview",
                        type="filepath",
                        interactive=False,
                    )
                vs_converted_state = gr.State(value=None)

                with gr.Row():
                    vs_model = gr.Dropdown(
                        choices=_voice_model_choices(),
                        value=_voice_model_choices()[0][1],
                        label="Female Voice Model (assets/voice_models/)",
                    )
                    vs_pitch = gr.Slider(-12, 16, value=10, step=1, label="Pitch Shift (Semitones; +9 to +11 recommended)")
                    vs_f0 = gr.Dropdown(["rmvpe", "harvest", "pm", "crepe"], value="rmvpe", label="Pitch Extractor (F0)")
                with gr.Row():
                    vs_index_rate = gr.Slider(0.0, 1.0, value=0.65, step=0.05, label="Timbre / Index Blend")
                    vs_protect = gr.Slider(0.0, 0.5, value=0.33, step=0.03, label="Consonant Protection")
                    vs_device = gr.Dropdown(["auto", "cuda", "cpu"], value="auto", label="Compute Device")

                with gr.Row():
                    vs_convert_btn = gr.Button("Convert Voice", variant="primary")
                    vs_export_btn = gr.Button("Export Converted WAV")
                    vs_send_btn = gr.Button("Send Converted Voice to Reel Editor")
                vs_log = gr.Textbox(label="Voice Studio Status", lines=4, interactive=False)

                with gr.Accordion("Import Licensed RVC v2 Voice Model (.pth + optional .index)", open=False):
                    with gr.Row():
                        imp_name = gr.Textbox(label="Model Name", placeholder="e.g. indian_female_mature")
                        imp_license = gr.Textbox(label="License / Source Note", value="Licensed RVC v2 model")
                    with gr.Row():
                        imp_pth = gr.File(label="RVC v2 Checkpoint (.pth)", type="filepath")
                        imp_idx = gr.File(label="Optional Feature Index (.index)", type="filepath")
                    imp_btn = gr.Button("Import Model", size="sm")

            with gr.Tab("5. Render & Export", id="render"):
                gr.Markdown(
                    "**Engine Guide:** **Remotion** supports animated captions (`pop`/`bounce`/`highlight`/`fade`), "
                    "2D Anime Avatar lip-sync, hook title, and progress bar. **FFmpeg NVENC** is fastest on GTX 1650 "
                    "for B-Roll or Original Video with ASS captions (no 2D Anime Avatar)."
                )
                with gr.Row():
                    render_engine = gr.Radio(
                        ["Remotion (Animated Captions + Anime Avatar)", "FFmpeg NVENC (Fastest, No Avatar)"],
                        value="Remotion (Animated Captions + Anime Avatar)",
                        label="Render Engine",
                    )
                    output_name = gr.Textbox(value="my_reel", label="Output Filename Prefix (saved to Export/)")
                render_btn = gr.Button("Step 2: Render Final 1080×1920 MP4", variant="primary")
                render_log = gr.Textbox(label="Render Log", lines=10, interactive=False)
                video_out = gr.Video(label="Final Reel Preview")

            with gr.Tab("6. Instagram Insights", id="insights"):
                ig_conn_md = gr.Markdown(_ig_connection_markdown())
                with gr.Row():
                    ig_limit = gr.Slider(5, 50, value=15, step=5, label="Recent Posts to Fetch")
                    ig_refresh_btn = gr.Button("Refresh Insights", variant="primary")
                ig_profile_md = gr.Markdown("")
                ig_posts_table = gr.Dataframe(
                    headers=["Type", "Views", "Reach", "Likes", "Comments", "Saves", "Shares", "Engagement", "Caption"],
                    datatype=["str"] * 9,
                    interactive=False,
                    label="Media Performance (Unavailable metrics shown as 'Unavailable', never 0)",
                )
                with gr.Accordion("Public Creator/Business Competitor Lookup", open=False):
                    with gr.Row():
                        ig_comp_handle = gr.Textbox(label="Public Handle (without @)", placeholder="e.g. creators")
                        ig_comp_limit = gr.Slider(5, 25, value=10, step=5, label="Posts")
                        ig_comp_btn = gr.Button("Fetch Competitor Posts", size="sm")
                    ig_comp_md = gr.Markdown("")
                    ig_comp_table = gr.Dataframe(
                        headers=["Type", "Likes", "Comments", "Caption"],
                        datatype=["str", "str", "str", "str"],
                        interactive=False,
                    )

            with gr.Tab("7. System Health & Settings", id="settings"):
                gr.Markdown("### System Health, GPU & Dependencies")
                health_md = gr.Markdown(_format_health_markdown())
                refresh_health_btn = gr.Button("Refresh Health Check", size="sm")
                refresh_health_btn.click(fn=_format_health_markdown, outputs=[health_md])

        # Dashboard navigation & New Project
        refresh_dash_btn.click(fn=lambda: build_dashboard_html(), outputs=[dashboard_html])
        nav_input_btn.click(fn=lambda: gr.Tabs(selected="input"), outputs=[main_tabs])
        nav_voice_btn.click(fn=lambda: gr.Tabs(selected="voice"), outputs=[main_tabs])
        nav_render_btn.click(fn=lambda: gr.Tabs(selected="render"), outputs=[main_tabs])
        nav_insights_btn.click(fn=lambda: gr.Tabs(selected="insights"), outputs=[main_tabs])
        new_proj_btn.click(
            fn=step_new_project,
            outputs=[
                prepared_state, prep_audio_preview, edited_subs, transcript_json_state,
                prep_log, video_out, render_log, dashboard_html, main_tabs,
            ],
        )

        vs_refresh_btn.click(
            fn=lambda: (gr.update(choices=_voice_model_choices(), value=_voice_model_choices()[0][1]), _format_voice_studio_status()),
            outputs=[vs_model, vs_status_md],
        )
        imp_btn.click(
            fn=step_import_voice_model,
            inputs=[imp_name, imp_pth, imp_idx, imp_license],
            outputs=[vs_model, vs_status_md, vs_log],
        )
        vs_convert_btn.click(
            fn=step_convert_voice,
            inputs=[vs_input_audio, vs_model, vs_pitch, vs_f0, vs_index_rate, vs_protect, vs_device],
            outputs=[vs_converted_audio, vs_converted_state, vs_log],
            concurrency_limit=1,
        )
        vs_export_btn.click(
            fn=step_export_converted_voice,
            inputs=[vs_converted_state],
            outputs=[vs_log],
        )
        vs_send_btn.click(
            fn=step_send_voice_to_reel,
            inputs=[vs_converted_state],
            outputs=[prepared_state, prep_audio_preview, vs_log],
        )

        prep_btn.click(
            fn=step_prepare_and_transcribe,
            inputs=[
                media_in, do_trim, noise_db, min_silence, padding_s,
                whisper_model, language, caption_script, initial_prompt,
            ],
            outputs=[prepared_state, prep_audio_preview, edited_subs, transcript_json_state, prep_log],
            concurrency_limit=1,
        )
        switch_script_btn.click(
            fn=step_switch_caption_script,
            inputs=[transcript_json_state, script_switch, edited_subs],
            outputs=[edited_subs, script_status],
        )
        mix_preview_btn.click(
            fn=step_preview_audio_mix,
            inputs=[
                prepared_state, music_up, music_vol, ducking, ducking_intensity,
                fade_in_s, fade_out_s, sfx_up, sfx_vol, keep_voice_raw,
            ],
            outputs=[mix_preview_audio, mix_preview_status],
        )
        render_btn.click(
            fn=step_render_reel,
            inputs=[
                prepared_state, edited_subs, transcript_json_state,
                mode, avatar_pack, avatar_video_up, broll_up,
                shot_duration, transition_name, cinematic_zoom, bg_mode,
                music_up, music_vol, ducking, ducking_intensity,
                fade_in_s, fade_out_s, sfx_up, sfx_vol, keep_voice_raw,
                hook_title, font_name, font_size, caption_animation,
                accent_color, text_color, words_per_chunk, uppercase,
                show_progress, show_safe_zones, render_engine, output_name,
            ],
            outputs=[video_out, render_log],
            concurrency_limit=1,
        )

        ig_refresh_btn.click(
            fn=step_load_ig_insights,
            inputs=[ig_limit],
            outputs=[ig_conn_md, ig_profile_md, ig_posts_table],
        )
        ig_comp_btn.click(
            fn=step_lookup_ig_competitor,
            inputs=[ig_comp_handle, ig_comp_limit],
            outputs=[ig_comp_md, ig_comp_table],
        )

    return demo


if __name__ == "__main__":
    import os

    if "--gradio" in sys.argv:
        app = build_ui()
        env_port = os.environ.get("GRADIO_SERVER_PORT")
        if env_port and env_port.isdigit():
            app.launch(server_name="127.0.0.1", server_port=int(env_port), inbrowser=True)
        else:
            for port in range(7861, 7875):
                try:
                    app.launch(server_name="127.0.0.1", server_port=port, inbrowser=True)
                    break
                except OSError:
                    if port == 7874:
                        app.launch(server_name="127.0.0.1", server_port=None, inbrowser=True)
                    else:
                        print(f"Port {port} is busy or reserved; trying {port + 1}...")
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from server import launch_studio

        launch_studio()
