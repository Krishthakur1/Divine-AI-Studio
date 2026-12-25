"""Neural Cut AI Studio — FastAPI Backend Server.

Serves the Stitch-inspired web studio UI on http://127.0.0.1:7861 and bridges
all 10 studio views to the local Python/FFmpeg/Whisper/Rhubarb/Remotion/RVC pipeline.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

PROJECT_ROOT = Path(__file__).resolve().parent.parent
APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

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
    STYLE_DIR,
    WORK_DIR,
    check_dependencies,
    check_disk_space,
    cleanup_job_dir,
    cleanup_stale_jobs,
    configure_model_caches,
    create_job_dir,
    ensure_not_raw_overwrite,
    get_duration,
    get_ffmpeg,
    has_audio_stream,
    has_video_stream,
    is_audio_only,
    list_fonts,
    load_style,
    run_cmd,
    validate_output_video,
)
from render_remotion import render_with_remotion
from transcribe import (
    apply_caption_script,
    chunk_words,
    devanagari_to_roman,
    normalize_words,
    transcribe_media,
    write_ass,
)
from trim_silence import trim_silence
from tts_voice import SPIRITUAL_PRESETS, generate_spiritual_tts
from studio_services import (
    EXPORT_FORMATS,
    cancel_render_job,
    create_project,
    create_render_job,
    detect_ffmpeg_encoders,
    generate_image_to_video,
    generate_text_to_video_local,
    get_ai_providers_status,
    get_project,
    get_render_job,
    list_projects,
    list_render_jobs,
    rename_project,
    save_project,
    timeline_apply_adjustments,
    timeline_split_clip,
    timeline_trim_clip,
    update_render_job,
)
from voice_studio import (
    VOICE_EXPORT_DIR,
    convert_voice,
    get_voice_studio_status,
    import_voice_model,
    list_voice_models,
)

CACHE_DIR = configure_model_caches()
JOBS_DIR = WORK_DIR / "jobs"
JOBS_DIR.mkdir(parents=True, exist_ok=True)
STATIC_DIR.mkdir(parents=True, exist_ok=True)

_JOB_LOCK = threading.Lock()
_TS_LINE_RE = re.compile(
    r"^\s*(-?\d+(?:\.\d+)?)\s*-\s*(-?\d+(?:\.\d+)?)\s*(?:\[est\])?\s*:\s*(.*)$",
    re.IGNORECASE,
)

app = FastAPI(title="Neural Cut AI Studio", version="2.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
if (PROJECT_ROOT / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(PROJECT_ROOT / "assets")), name="assets")


def _get_gpu_telemetry() -> dict[str, Any]:
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.used,memory.total,utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=3,
        ).strip()
        if out:
            parts = [p.strip() for p in out.splitlines()[0].split(",")]
            if len(parts) >= 4:
                name = parts[0].replace("NVIDIA GeForce ", "")
                used = int(float(parts[1]))
                total = max(1, int(float(parts[2])))
                util = int(float(parts[3]))
                vram_pct = round(used * 100 / total)
                return {
                    "available": True,
                    "name": name,
                    "vram_used_mb": used,
                    "vram_total_mb": total,
                    "vram_pct": vram_pct,
                    "gpu_util_pct": util,
                }
    except Exception:
        pass
    return {
        "available": False,
        "name": "CPU Mode",
        "vram_used_mb": 0,
        "vram_total_mb": 0,
        "vram_pct": 0,
        "gpu_util_pct": 0,
    }


def _save_upload(upload: UploadFile | None, dest_dir: Path, fallback_name: str) -> Path | None:
    if upload is None or not upload.filename:
        return None
    dest_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(upload.filename).name or fallback_name
    dest = dest_dir / safe_name
    if dest.exists():
        dest = dest_dir / f"{dest.stem}_{abs(hash(safe_name)) % 10000}{dest.suffix}"
    with dest.open("wb") as f:
        shutil.copyfileobj(upload.file, f)
    return dest


def _job_url(path: Path | None) -> str | None:
    if not path:
        return None
    try:
        rel = path.resolve().relative_to(JOBS_DIR.resolve())
        return "/media/job/" + rel.as_posix()
    except Exception:
        return None


def _list_avatars() -> list[dict[str, Any]]:
    packs: list[dict[str, Any]] = []
    if not AVATARS_DIR.exists():
        return packs
    for d in sorted(AVATARS_DIR.iterdir()):
        if d.is_dir() and (d / "head_neutral.png").is_file():
            expressions = [
                f.stem.replace("head_", "")
                for f in sorted(d.glob("head_*.png"))
            ]
            packs.append({
                "id": d.name,
                "name": d.name.replace("_", " ").title(),
                "thumbnail": f"/assets/avatars/{d.name}/head_neutral.png",
                "expressions": expressions,
            })
    packs.sort(key=lambda x: (0 if x["id"] == "aria_cyber" else 1, x["id"]))
    return packs


def _list_exports() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if not EXPORT_DIR.exists():
        return items
    files = sorted(
        (f for f in EXPORT_DIR.glob("*.mp4") if f.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for f in files[:24]:
        st = f.stat()
        items.append({
            "filename": f.name,
            "url": f"/media/export/{f.name}",
            "size_mb": round(st.st_size / (1024 * 1024), 2),
            "modified": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
        })
    return items


def _list_broll_library() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if not BROLL_DIR.exists():
        return items
    exts = {".mp4", ".mov", ".mkv", ".webm", ".png", ".jpg", ".jpeg", ".webp"}
    for f in sorted(BROLL_DIR.iterdir()):
        if f.is_file() and f.suffix.lower() in exts:
            items.append({
                "filename": f.name,
                "url": f"/assets/broll/{f.name}",
                "kind": "image" if f.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"} else "video",
                "size_mb": round(f.stat().st_size / (1024 * 1024), 2),
            })
    return items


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
    tokens: list[str], span_start: float, span_end: float, estimated: bool = True
) -> list[dict[str, Any]]:
    if not tokens:
        return []
    total_dur = max(0.06 * len(tokens), span_end - span_start)
    weights = [max(1, len(t)) for t in tokens]
    weight_sum = sum(weights)
    cursor = max(0.0, span_start)
    out: list[dict[str, Any]] = []
    for idx, tok in enumerate(tokens):
        dur = total_dur * (weights[idx] / weight_sum)
        end = cursor + max(0.04, dur)
        out.append({
            "word": tok,
            "start": round(cursor, 3),
            "end": round(end, 3),
            "estimated": estimated,
        })
        cursor = end
    return out


def _align_plain_text_to_words(
    original_words: list[dict[str, Any]], edited_text: str
) -> list[dict[str, Any]]:
    import difflib
    import math

    new_tokens = [t.strip() for t in re.split(r"\s+", edited_text.strip()) if t.strip()]
    if not new_tokens:
        return []
    if not original_words:
        return _split_tokens_across_span(new_tokens, 0.0, max(1.0, len(new_tokens) * 0.4), estimated=True)

    orig_tokens = [str(w.get("word", "")).strip() for w in original_words]
    matcher = difflib.SequenceMatcher(a=[t.lower() for t in orig_tokens], b=[t.lower() for t in new_tokens])
    out: list[dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(j2 - j1):
                src = original_words[i1 + k]
                out.append({
                    "word": new_tokens[j1 + k],
                    "start": float(src["start"]),
                    "end": float(src["end"]),
                    "estimated": bool(src.get("estimated", False)),
                })
        elif tag == "replace":
            span_start = float(original_words[i1]["start"])
            span_end = float(original_words[i2 - 1]["end"])
            if (i2 - i1) == (j2 - j1):
                for k in range(j2 - j1):
                    src = original_words[i1 + k]
                    out.append({
                        "word": new_tokens[j1 + k],
                        "start": float(src["start"]),
                        "end": float(src["end"]),
                        "estimated": bool(src.get("estimated", False)),
                    })
            else:
                out.extend(_split_tokens_across_span(new_tokens[j1:j2], span_start, span_end, estimated=True))
        elif tag == "insert":
            prev_end = float(original_words[i1 - 1]["end"]) if i1 > 0 else 0.0
            next_start = float(original_words[i1]["start"]) if i1 < len(original_words) else (prev_end + 0.4 * (j2 - j1))
            if next_start <= prev_end + 0.05:
                next_start = prev_end + 0.25 * (j2 - j1)
            out.extend(_split_tokens_across_span(new_tokens[j1:j2], prev_end, next_start, estimated=True))
    return normalize_words(out)


def _apply_simple_word_edits(
    original_words: list[dict[str, Any]],
    edited_text: str,
    warnings_out: list[str] | None = None,
) -> list[dict[str, Any]]:
    raw = (edited_text or "").strip()
    if not raw:
        return []
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    parsed_lines: list[dict[str, Any]] = []
    timestamped_count = 0
    invalid_ts_lines = 0

    for ln in lines:
        m = _TS_LINE_RE.match(ln)
        if m:
            timestamped_count += 1
            start_s = float(m.group(1))
            end_s = float(m.group(2))
            word_text = m.group(3).strip()
            if start_s < 0 or end_s <= start_s:
                invalid_ts_lines += 1
                continue
            tokens = [t for t in re.split(r"\s+", word_text) if t]
            if not tokens:
                continue
            if len(tokens) == 1:
                parsed_lines.append({
                    "word": tokens[0],
                    "start": round(start_s, 3),
                    "end": round(end_s, 3),
                    "estimated": "[est]" in ln.lower(),
                })
            else:
                parsed_lines.extend(_split_tokens_across_span(tokens, start_s, end_s, estimated=True))

    if timestamped_count > 0:
        if invalid_ts_lines and warnings_out is not None:
            warnings_out.append(f"Skipped {invalid_ts_lines} line(s) with invalid timestamps.")
        return normalize_words(parsed_lines)
    return _align_plain_text_to_words(original_words, raw)


def _load_export_presets() -> dict[str, Any]:
    p = STYLE_DIR / "export_presets.json"
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"default": "reel_nvenc", "presets": {}}


@app.get("/")
def serve_index() -> FileResponse:
    index = STATIC_DIR / "index.html"
    if not index.is_file():
        raise HTTPException(status_code=404, detail="Studio UI not found.")
    return FileResponse(str(index))


@app.get("/media/export/{filename}")
def serve_export(filename: str) -> FileResponse:
    target = (EXPORT_DIR / Path(filename).name).resolve()
    if not target.is_file() or target.parent != EXPORT_DIR.resolve():
        raise HTTPException(status_code=404, detail="Export not found.")
    return FileResponse(str(target), media_type="video/mp4")


@app.get("/media/voice_export/{filename}")
def serve_voice_export(filename: str) -> FileResponse:
    target = (VOICE_EXPORT_DIR / Path(filename).name).resolve()
    if not target.is_file() or target.parent != VOICE_EXPORT_DIR.resolve():
        raise HTTPException(status_code=404, detail="Voice export not found.")
    return FileResponse(str(target), media_type="audio/wav")


@app.get("/media/job/{job_path:path}")
def serve_job_media(job_path: str) -> FileResponse:
    target = (JOBS_DIR / job_path).resolve()
    if not target.is_file() or not str(target).startswith(str(JOBS_DIR.resolve())):
        raise HTTPException(status_code=404, detail="Job media not found.")
    return FileResponse(str(target))


@app.get("/api/bootstrap")
def api_bootstrap() -> dict[str, Any]:
    rep = check_dependencies()
    ok_disk, disk_msg = check_disk_space(min_free_gb=0.6)
    vs = get_voice_studio_status()
    ig_configured = ig_is_configured()
    ig_cfg: dict[str, Any] = {}
    if ig_configured:
        try:
            ig_cfg = get_config()
        except InstagramAPIError:
            ig_configured = False
    devi_hero = "/assets/avatars/devi/head_happy.png" if (AVATARS_DIR / "devi" / "head_happy.png").is_file() else "/assets/avatars/aria_cyber/head_happy.png"
    return {
        "gpu": _get_gpu_telemetry(),
        "health": rep,
        "disk": {"ok": ok_disk, "detail": disk_msg},
        "hf_cache": str(CACHE_DIR),
        "devi_hero": devi_hero,
        "avatars": _list_avatars(),
        "fonts": list_fonts(),
        "transitions": SUPPORTED_TRANSITIONS,
        "style": load_style(),
        "export_presets": _load_export_presets(),
        "export_formats": EXPORT_FORMATS,
        "encoders": detect_ffmpeg_encoders(),
        "providers": get_ai_providers_status(),
        "projects": list_projects(),
        "render_queue": list_render_jobs(),
        "exports": _list_exports(),
        "broll_library": _list_broll_library(),
        "voice_status": vs,
        "voice_models": list_voice_models(),
        "ig": {
            "configured": ig_configured,
            "auth_flow": get_auth_flow_name(ig_cfg.get("api_base", "")) if ig_configured else "Not Configured",
            "handle": ig_cfg.get("handle", ""),
            "ig_user_id": ig_cfg.get("ig_user_id", ""),
        },
    }


@app.post("/api/prepare")
async def api_prepare(
    media_file: UploadFile = File(...),
    do_trim: bool = Form(True),
    noise_db: float = Form(-35.0),
    min_silence: float = Form(0.45),
    padding_s: float = Form(0.08),
    whisper_model: str = Form("small"),
    language: str = Form("auto"),
    caption_script: str = Form("roman_hinglish"),
    initial_prompt: str = Form(""),
) -> JSONResponse:
    def _work() -> dict[str, Any]:
        if not _JOB_LOCK.acquire(blocking=False):
            return {"ok": False, "error": "Another job is already running. Please wait."}
        try:
            cleanup_stale_jobs("ui_prep_", max_age_hours=24.0)
            ok, disk_msg = check_disk_space(min_free_gb=0.6)
            if not ok:
                return {"ok": False, "error": disk_msg}

            job_dir = create_job_dir("ui_prep")
            staged = _save_upload(media_file, job_dir / "input", "input_media")
            if not staged or not has_audio_stream(staged):
                return {"ok": False, "error": "Uploaded file has no audio track to trim or transcribe."}

            info = summarize(staged)
            logs = [
                f"Job folder: {job_dir.name} (Raw/ untouched)",
                f"Loaded: {staged.name} ({info['duration_s']}s, audio_only={is_audio_only(staged)})",
            ]
            active_media = staged
            if do_trim:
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
                    f"(removed {rep['removed_duration_s']}s)"
                )

            lang_val = None if (not language or language == "auto") else language
            tr = transcribe_media(
                active_media,
                model_size=whisper_model,
                language=lang_val,
                caption_script=caption_script,
                initial_prompt=initial_prompt,
                output_dir=job_dir,
            )
            tr_data = json.loads(Path(tr["json"]).read_text(encoding="utf-8"))
            words = tr_data.get("words", [])
            logs.append(
                f"Transcribed {len(words)} words (lang={tr['language']}, device={tr['device']} {tr['compute_type']})."
            )
            return {
                "ok": True,
                "prepared_path": str(active_media),
                "media_url": _job_url(active_media),
                "is_audio_only": is_audio_only(active_media),
                "duration_s": get_duration(active_media),
                "words": words,
                "lines_text": _words_to_lines(words),
                "transcript_json": json.dumps(tr_data, ensure_ascii=False),
                "logs": "\n".join(logs),
            }
        except Exception as exc:
            return {"ok": False, "error": f"{exc}\n{traceback.format_exc()[-600:]}"}
        finally:
            _JOB_LOCK.release()

    res = await run_in_threadpool(_work)
    return JSONResponse(res, status_code=200 if res.get("ok") else 400)


class ScriptSwitchRequest(BaseModel):
    transcript_json: str
    caption_script: str
    edited_lines: str = ""


@app.post("/api/subtitles/switch_script")
def api_switch_script(req: ScriptSwitchRequest) -> JSONResponse:
    try:
        if not req.transcript_json or req.transcript_json.strip() in {"", "[]", "{}"}:
            return JSONResponse({"ok": False, "error": "Run Prepare & Transcribe first."}, status_code=400)
        data = json.loads(req.transcript_json)
        raw_words = data.get("raw_words") or data.get("words") or []
        if not raw_words:
            return JSONResponse({"ok": True, "lines_text": "", "note": "Transcript is empty (0 words)."})

        stored_lines = _words_to_lines(normalize_words(data.get("words") or []))
        user_modified = bool(req.edited_lines.strip()) and req.edited_lines.strip() != stored_lines.strip()
        if user_modified and req.caption_script == "roman_hinglish":
            warnings: list[str] = []
            parsed = _apply_simple_word_edits(raw_words, req.edited_lines, warnings_out=warnings)
            converted = [{**w, "word": devanagari_to_roman(str(w.get("word", "")))} for w in parsed]
            return JSONResponse({
                "ok": True,
                "lines_text": _words_to_lines(converted),
                "note": "Converted edited subtitles to Roman Hinglish.",
            })

        converted = normalize_words(apply_caption_script(raw_words, caption_script=req.caption_script))
        return JSONResponse({
            "ok": True,
            "lines_text": _words_to_lines(converted),
            "note": f"Switched to {req.caption_script} ({len(converted)} words).",
        })
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


@app.post("/api/audio/preview")
async def api_audio_preview(
    prepared_media_path: str = Form(...),
    music_volume: float = Form(0.18),
    enable_ducking: bool = Form(True),
    ducking_intensity: float = Form(0.55),
    fade_in_s: float = Form(0.4),
    fade_out_s: float = Form(0.8),
    sfx_volume: float = Form(0.65),
    keep_voice_raw: bool = Form(True),
    music_file: UploadFile | None = File(None),
    sfx_file: UploadFile | None = File(None),
) -> JSONResponse:
    def _work() -> dict[str, Any]:
        if not _JOB_LOCK.acquire(blocking=False):
            return {"ok": False, "error": "Another job is already running."}
        try:
            voice_src = Path(prepared_media_path)
            if not voice_src.is_file():
                return {"ok": False, "error": "Prepared media not found. Run Prepare & Transcribe first."}
            cleanup_stale_jobs("ui_mix_", max_age_hours=6.0)
            mix_job = create_job_dir("ui_mix")
            music_path = _save_upload(music_file, mix_job / "music", "bgm.mp3")
            sfx_path = _save_upload(sfx_file, mix_job / "sfx", "sfx.wav")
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
            return {
                "ok": True,
                "preview_url": _job_url(out_wav),
                "duration_s": round(get_duration(out_wav), 2),
                "message": f"Audio preview ready ({get_duration(out_wav):.2f}s)." + (
                    " Warnings: " + " | ".join(warnings) if warnings else ""
                ),
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            _JOB_LOCK.release()

    res = await run_in_threadpool(_work)
    return JSONResponse(res, status_code=200 if res.get("ok") else 400)


@app.post("/api/render")
async def api_render(
    prepared_media_path: str = Form(...),
    edited_subtitles_text: str = Form(""),
    transcript_json: str = Form("[]"),
    mode: str = Form("2D Anime Avatar (Local Lip-Sync)"),
    avatar_pack: str = Form("aria_cyber"),
    shot_duration: float = Form(3.0),
    transition_name: str = Form("fade"),
    cinematic_zoom: bool = Form(True),
    bg_mode: str = Form("crop"),
    music_volume: float = Form(0.18),
    enable_ducking: bool = Form(True),
    ducking_intensity: float = Form(0.55),
    fade_in_s: float = Form(0.4),
    fade_out_s: float = Form(0.8),
    sfx_volume: float = Form(0.65),
    keep_voice_raw: bool = Form(True),
    hook_title: str = Form(""),
    font_name: str = Form("Arial Black"),
    font_size: int = Form(74),
    caption_animation: str = Form("pop"),
    accent_color: str = Form("#FFD400"),
    text_color: str = Form("#FFFFFF"),
    words_per_chunk: int = Form(3),
    uppercase: bool = Form(True),
    show_progress: bool = Form(True),
    show_safe_zones: bool = Form(False),
    render_engine: str = Form("FFmpeg NVENC"),
    export_preset: str = Form("reel_nvenc"),
    output_name: str = Form("neural_cut_reel"),
    avatar_video_file: UploadFile | None = File(None),
    broll_files: list[UploadFile] | None = File(None),
    music_file: UploadFile | None = File(None),
    sfx_file: UploadFile | None = File(None),
) -> JSONResponse:
    def _work() -> dict[str, Any]:
        if not _JOB_LOCK.acquire(blocking=False):
            return {"ok": False, "error": "Another render or transcription job is already running."}
        render_job_dir: Path | None = None
        try:
            voice_src = Path(prepared_media_path)
            if not voice_src.is_file() or not has_audio_stream(voice_src):
                return {"ok": False, "error": "Prepared media not found or has no audio stream."}
            ok, disk_msg = check_disk_space(min_free_gb=0.6)
            if not ok:
                return {"ok": False, "error": disk_msg}

            duration_s = get_duration(voice_src)
            render_job_dir = create_job_dir("ui_render")
            logs = [f"Render job: {render_job_dir.name} | {duration_s:.2f}s | Mode: {mode}"]

            orig_words: list[dict[str, Any]] = []
            if transcript_json and transcript_json.strip() not in {"", "[]", "{}"}:
                parsed = json.loads(transcript_json)
                orig_words = normalize_words(parsed.get("words", parsed) if isinstance(parsed, dict) else parsed)

            edit_warnings: list[str] = []
            words = _apply_simple_word_edits(orig_words, edited_subtitles_text, warnings_out=edit_warnings)
            tr_file_path = render_job_dir / "edited_transcript.json"
            tr_file_path.write_text(json.dumps({"words": words}, indent=2, ensure_ascii=False), encoding="utf-8")

            visual_bed: Path | None = None
            avatar_dir: Path | None = None
            lip_sync_data: dict[str, Any] | None = None
            cut_times: list[float] = []

            if mode == "Original Video (with cuts/zooms)":
                if is_audio_only(voice_src) or not has_video_stream(voice_src):
                    return {"ok": False, "error": "Input is audio-only. Choose 2D Anime Avatar or B-Roll mode."}
                visual_bed = voice_src
            elif mode == "AI Avatar Video (from Colab/MuseTalk/SadTalker)":
                visual_bed = _save_upload(avatar_video_file, render_job_dir / "avatar_vid", "avatar.mp4")
                if not visual_bed or not has_video_stream(visual_bed):
                    return {"ok": False, "error": "Upload a valid AI Avatar .mp4 video."}
            else:
                broll_paths: list[Path] = []
                if broll_files:
                    for bf in broll_files:
                        cp = _save_upload(bf, render_job_dir / "broll", "broll.mp4")
                        if cp:
                            broll_paths.append(cp)
                elif BROLL_DIR.exists():
                    broll_paths = [
                        f for f in sorted(BROLL_DIR.iterdir())
                        if f.is_file() and f.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm", ".png", ".jpg", ".jpeg", ".webp"}
                    ]
                if broll_paths:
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
                if mode == "2D Anime Avatar (Local Lip-Sync)":
                    avatar_dir = AVATARS_DIR / avatar_pack
                    if not (avatar_dir / "head_neutral.png").is_file():
                        return {"ok": False, "error": f"Avatar pack '{avatar_pack}' missing head_neutral.png."}
                    dialog_text = " ".join(w["word"] for w in words) if words else None
                    ls_json = generate_lipsync(
                        voice_src,
                        render_job_dir / "lipsync.json",
                        transcript_path=tr_file_path,
                        dialog_text=dialog_text,
                    )
                    lip_sync_data = json.loads(ls_json.read_text(encoding="utf-8"))
                    logs.append(f"Lip-sync: {len(lip_sync_data['mouthCues'])} cues, {len(lip_sync_data['blinks'])} blinks")

            music_path = _save_upload(music_file, render_job_dir / "music", "bgm.mp3")
            sfx_path = _save_upload(sfx_file, render_job_dir / "sfx", "sfx.wav")
            sfx_events = [{"path": str(sfx_path), "time": t, "volume": float(sfx_volume)} for t in cut_times] if sfx_path else []
            if sfx_path and not sfx_events and hook_title.strip():
                sfx_events = [{"path": str(sfx_path), "time": 0.05, "volume": float(sfx_volume)}]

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
            )

            safe_stem = "".join(c if c.isalnum() or c in "-_" else "_" for c in (output_name.strip() or "reel")).strip("_") or "reel"
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            out_mp4 = (EXPORT_DIR / f"{safe_stem}_{stamp}.mp4").resolve()
            ensure_not_raw_overwrite(out_mp4)

            use_remotion = render_engine.startswith("Remotion") or lip_sync_data is not None
            if use_remotion:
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
                    return {"ok": False, "error": "Choose a visual source (Original Video, B-Roll, or 2D Avatar)."}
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
                muxed = render_job_dir / "muxed.mp4"
                run_cmd([
                    get_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(visual_bed), "-i", str(mixed_audio),
                    "-map", "0:v", "-map", "1:a", "-shortest",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", str(muxed),
                ])
                render_reel(
                    muxed,
                    out_mp4,
                    ass_path=ass_path if chunks else None,
                    bg_mode=bg_mode,
                    preset_name=export_preset or "reel_nvenc",
                    normalize_audio=False,
                )

            validate_output_video(out_mp4, require_instagram_spec=True)
            out_info = summarize(out_mp4, loudness=True)
            logs.append(f"DONE! {out_mp4.name} ({out_info['video']['width']}x{out_info['video']['height']} @ {out_info['video']['fps']}fps, {out_info['size_mb']} MB)")
            return {
                "ok": True,
                "output_path": str(out_mp4),
                "filename": out_mp4.name,
                "video_url": f"/media/export/{out_mp4.name}",
                "spec": out_info,
                "logs": "\n".join(logs),
                "exports": _list_exports(),
            }
        except Exception as exc:
            return {"ok": False, "error": f"{exc}\n{traceback.format_exc()[-800:]}"}
        finally:
            cleanup_job_dir(render_job_dir)
            _JOB_LOCK.release()

    res = await run_in_threadpool(_work)
    return JSONResponse(res, status_code=200 if res.get("ok") else 400)


@app.post("/api/voice/import")
async def api_voice_import(
    model_name: str = Form(...),
    license_note: str = Form(""),
    pth_file: UploadFile = File(...),
    index_file: UploadFile | None = File(None),
) -> JSONResponse:
    def _work() -> dict[str, Any]:
        tmp_dir = create_job_dir("ui_voice_imp")
        try:
            pth_p = _save_upload(pth_file, tmp_dir, "model.pth")
            idx_p = _save_upload(index_file, tmp_dir, "model.index")
            entry = import_voice_model(model_name, str(pth_p), str(idx_p) if idx_p else None, license_note=license_note)
            return {"ok": True, "entry": entry, "models": list_voice_models()}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            cleanup_job_dir(tmp_dir)

    res = await run_in_threadpool(_work)
    return JSONResponse(res, status_code=200 if res.get("ok") else 400)



@app.post("/api/voice/convert")
async def api_voice_convert(
    model_id: str = Form(...),
    pitch_shift: int = Form(8),
    index_rate: float = Form(0.55),
    rms_mix_rate: float = Form(0.25),
    protect: float = Form(0.35),
    f0_method: str = Form("rmvpe"),
    trim_silence_first: bool = Form(False),
    prepared_media_path: str = Form(""),
    input_file: UploadFile | None = File(None),
) -> JSONResponse:

    def _work() -> dict[str, Any]:
        if not _JOB_LOCK.acquire(blocking=False):
            return {
                "ok": False,
                "error": "Another job is already running. Please wait.",
            }

        trimmed_src: Path | None = None

        try:
            cleanup_stale_jobs("ui_voice_", max_age_hours=12.0)

            job_dir = create_job_dir("ui_voice")

            # Get input audio
            src: Path | None = None

            if input_file and input_file.filename:
                src = _save_upload(
                    input_file,
                    job_dir / "input",
                    "voice.wav",
                )

            elif prepared_media_path and Path(prepared_media_path).is_file():
                src = Path(prepared_media_path)

            if not src:
                return {
                    "ok": False,
                    "error": "Upload a voice file or prepare media in the Editor first.",
                }

            # Optional silence trimming
            conversion_src = src
            trim_note = ""

            if trim_silence_first:
                trimmed_src = job_dir / f"{src.stem}_trimmed_for_rvc.wav"

                trim_report = trim_silence(
                    src,
                    trimmed_src,
                    preset_name=None,
                    edl_path=job_dir / "voice_trim.edl.json",
                )

                conversion_src = trimmed_src

                trim_note = (
                    f" Silence trimmed: "
                    f"{trim_report['original_duration_s']}s -> "
                    f"{trim_report['kept_duration_s']}s "
                    f"(removed {trim_report['removed_duration_s']}s)."
                )

            # Final converted audio
            out_wav = job_dir / f"{src.stem}_female_ai.wav"

            rep = convert_voice(
                conversion_src,
                out_wav,
                model_id=model_id,
                pitch_shift=int(pitch_shift),
                index_rate=float(index_rate),
                rms_mix_rate=float(rms_mix_rate),
                protect=float(protect),
                f0_method=f0_method,
            )

            return {
                "ok": True,
                "source_url": (
                    _job_url(src)
                    if str(src).startswith(str(JOBS_DIR))
                    else None
                ),
                "converted_path": str(out_wav),
                "converted_url": _job_url(out_wav),
                "message": (
                    f"Converted using '{rep['model']}' "
                    f"({rep['duration_s']}s, "
                    f"pitch {rep['pitch_shift']:+d})."
                    f"{trim_note}"
                ),
            }

        except Exception as exc:
            return {
                "ok": False,
                "error": str(exc),
            }

        finally:
            if trimmed_src is not None:
                trimmed_src.unlink(missing_ok=True)

            _JOB_LOCK.release()

    res = await run_in_threadpool(_work)

    return JSONResponse(
        res,
        status_code=200 if res.get("ok") else 400,
    )


class TTSRequest(BaseModel):
    text: str
    preset: str = "devi"


@app.post("/api/voice/tts")
async def api_voice_tts(req: TTSRequest) -> JSONResponse:
    def _work() -> dict[str, Any]:
        if not _JOB_LOCK.acquire(blocking=False):
            return {"ok": False, "error": "Another job is already running. Please wait."}
        try:
            cleanup_stale_jobs("ui_tts_", max_age_hours=12.0)
            job_dir = create_job_dir("ui_tts")
            out_wav = job_dir / f"spiritual_{req.preset.lower()}.wav"
            rep = generate_spiritual_tts(req.text, out_wav, preset=req.preset)
            return {
                "ok": True,
                "audio_path": str(out_wav),
                "audio_url": _job_url(out_wav),
                "duration_s": rep["duration_s"],
                "message": f"Generated {rep['preset']} ({rep['duration_s']}s).",
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            _JOB_LOCK.release()

    res = await run_in_threadpool(_work)
    return JSONResponse(res, status_code=200 if res.get("ok") else 400)


class VoiceExportRequest(BaseModel):
    converted_path: str


@app.post("/api/voice/export")
def api_voice_export(req: VoiceExportRequest) -> JSONResponse:
    src = Path(req.converted_path)

    if not src.is_file():
        return JSONResponse(
            {
                "ok": False,
                "error": "Convert a voice recording first.",
            },
            status_code=400,
        )

    VOICE_EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    dest = VOICE_EXPORT_DIR / f"voice_{stamp}_{src.stem}.wav"

    shutil.copy2(src, dest)

    return JSONResponse({
        "ok": True,
        "exported_path": str(dest),
        "download_url": f"/media/voice_export/{dest.name}",
        "message": f"Saved to {dest.name}",
    })


@app.get("/api/ig/insights")
def api_ig_insights(limit: int = 12) -> JSONResponse:
    try:
        if not ig_is_configured():
            return JSONResponse(
                {
                    "ok": False,
                    "error": "Instagram API is not configured in .env.",
                },
                status_code=400,
            )

        profile = fetch_profile()
        posts = fetch_posts(limit=int(limit))
        acct = fetch_account_insights(days=30)

        return JSONResponse({
            "ok": True,
            "profile": profile,
            "posts": posts,
            "account": acct,
        })

    except InstagramAPIError as exc:
        return JSONResponse(
            {"ok": False, "error": str(exc)},
            status_code=400,
        )


@app.get("/api/ig/competitor")
def api_ig_competitor(handle: str, limit: int = 6) -> JSONResponse:
    try:
        if not ig_is_configured():
            return JSONResponse(
                {
                    "ok": False,
                    "error": "Instagram API is not configured in .env.",
                },
                status_code=400,
            )

        comp = fetch_competitor(handle, limit=int(limit))

        return JSONResponse({
            "ok": True,
            "competitor": comp,
        })

    except InstagramAPIError as exc:
        return JSONResponse(
            {"ok": False, "error": str(exc)},
            status_code=400,
        )


# ---------------------------------------------------------------------------
# Project Persistence Endpoints
# ---------------------------------------------------------------------------

class ProjectCreateReq(BaseModel):
    name: str
    category: str = "Spiritual & Devotional"
    aspect_preset: str = "instagram_reels"


class ProjectSaveReq(BaseModel):
    updates: dict[str, Any]


class ProjectRenameReq(BaseModel):
    name: str


@app.get("/api/projects")
def api_list_projects() -> JSONResponse:
    return JSONResponse({"ok": True, "projects": list_projects()})


@app.post("/api/projects")
def api_create_project(req: ProjectCreateReq) -> JSONResponse:
    try:
        proj = create_project(req.name, req.category, req.aspect_preset)
        return JSONResponse({"ok": True, "project": proj})
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


@app.get("/api/projects/{project_id}")
def api_get_project(project_id: str) -> JSONResponse:
    try:
        return JSONResponse({"ok": True, "project": get_project(project_id)})
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=404)


@app.post("/api/projects/{project_id}/save")
def api_save_project(project_id: str, req: ProjectSaveReq) -> JSONResponse:
    try:
        proj = save_project(project_id, req.updates)
        return JSONResponse({"ok": True, "project": proj})
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


@app.post("/api/projects/{project_id}/rename")
def api_rename_project(project_id: str, req: ProjectRenameReq) -> JSONResponse:
    try:
        proj = rename_project(project_id, req.name)
        return JSONResponse({"ok": True, "project": proj})
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


# ---------------------------------------------------------------------------
# Render Queue & Background Worker Endpoints
# ---------------------------------------------------------------------------

@app.get("/api/render/queue")
def api_render_queue() -> JSONResponse:
    return JSONResponse({"ok": True, "jobs": list_render_jobs(), "exports": _list_exports()})


@app.post("/api/render/{job_id}/cancel")
def api_render_cancel(job_id: str) -> JSONResponse:
    job = cancel_render_job(job_id)
    if not job:
        return JSONResponse({"ok": False, "error": "Job not found."}, status_code=404)
    return JSONResponse({"ok": True, "job": job})


@app.post("/api/render/start")
async def api_render_start(
    prepared_media_path: str = Form(...),
    edited_subtitles_text: str = Form(""),
    transcript_json: str = Form("[]"),
    mode: str = Form("2D Anime Avatar (Local Lip-Sync)"),
    avatar_pack: str = Form("devi"),
    shot_duration: float = Form(3.0),
    transition_name: str = Form("fade"),
    cinematic_zoom: bool = Form(True),
    bg_mode: str = Form("crop"),
    music_volume: float = Form(0.18),
    enable_ducking: bool = Form(True),
    ducking_intensity: float = Form(0.55),
    fade_in_s: float = Form(0.4),
    fade_out_s: float = Form(0.8),
    sfx_volume: float = Form(0.65),
    keep_voice_raw: bool = Form(True),
    hook_title: str = Form(""),
    font_name: str = Form("Arial Black"),
    font_size: int = Form(74),
    caption_animation: str = Form("pop"),
    accent_color: str = Form("#F4C542"),
    text_color: str = Form("#FFFFFF"),
    words_per_chunk: int = Form(3),
    uppercase: bool = Form(True),
    show_progress: bool = Form(True),
    show_safe_zones: bool = Form(False),
    render_engine: str = Form("FFmpeg NVENC"),
    export_preset: str = Form("reel_nvenc"),
    export_format: str = Form("instagram_reels"),
    custom_width: int = Form(1080),
    custom_height: int = Form(1920),
    custom_fps: int = Form(30),
    output_name: str = Form("divine_studio_reel"),
    avatar_video_file: UploadFile | None = File(None),
    broll_files: list[UploadFile] | None = File(None),
    music_file: UploadFile | None = File(None),
    sfx_file: UploadFile | None = File(None),
) -> JSONResponse:
    voice_src = Path(prepared_media_path)
    if not voice_src.is_file() or not has_audio_stream(voice_src):
        return JSONResponse({"ok": False, "error": "Prepared media not found or has no audio stream."}, status_code=400)

    fmt_cfg = EXPORT_FORMATS.get(export_format, EXPORT_FORMATS["instagram_reels"])
    target_w = int(custom_width) if export_format == "custom" else int(fmt_cfg["width"])
    target_h = int(custom_height) if export_format == "custom" else int(fmt_cfg["height"])
    target_fps = int(custom_fps) if export_format == "custom" else int(fmt_cfg["fps"])

    job = create_render_job(output_name, export_format, render_engine)
    job_id = job["id"]
    render_job_dir = create_job_dir("ui_render")

    # Stage uploaded files before returning immediately
    av_staged = _save_upload(avatar_video_file, render_job_dir / "avatar_vid", "avatar.mp4")
    broll_staged: list[Path] = []
    if broll_files:
        for bf in broll_files:
            cp = _save_upload(bf, render_job_dir / "broll", "broll.mp4")
            if cp:
                broll_staged.append(cp)
    music_staged = _save_upload(music_file, render_job_dir / "music", "bgm.mp3")
    sfx_staged = _save_upload(sfx_file, render_job_dir / "sfx", "sfx.wav")

    def _bg_worker() -> None:
        if not _JOB_LOCK.acquire(blocking=True, timeout=600):
            update_render_job(job_id, status="failed", stage="Lock timeout", error="Another job held the lock too long.")
            cleanup_job_dir(render_job_dir)
            return
        try:
            update_render_job(job_id, status="running", progress=10, stage="Validating inputs", append_log=f"Job {job_id} started ({target_w}x{target_h} @ {target_fps}fps)")
            duration_s = get_duration(voice_src)
            orig_words: list[dict[str, Any]] = []
            if transcript_json and transcript_json.strip() not in {"", "[]", "{}"}:
                parsed = json.loads(transcript_json)
                orig_words = normalize_words(parsed.get("words", parsed) if isinstance(parsed, dict) else parsed)
            words = _apply_simple_word_edits(orig_words, edited_subtitles_text)
            tr_file_path = render_job_dir / "edited_transcript.json"
            tr_file_path.write_text(json.dumps({"words": words}, indent=2, ensure_ascii=False), encoding="utf-8")

            visual_bed: Path | None = None
            avatar_dir: Path | None = None
            lip_sync_data: dict[str, Any] | None = None
            cut_times: list[float] = []

            if mode == "Original Video (with cuts/zooms)":
                if is_audio_only(voice_src) or not has_video_stream(voice_src):
                    raise RuntimeError("Input is audio-only. Choose 2D Anime Avatar or B-Roll mode.")
                visual_bed = voice_src
            elif mode == "AI Avatar Video (from Colab/MuseTalk/SadTalker)":
                if not av_staged or not has_video_stream(av_staged):
                    raise RuntimeError("Upload a valid AI Avatar .mp4 video.")
                visual_bed = av_staged
            else:
                broll_paths = broll_staged
                if not broll_paths and BROLL_DIR.exists():
                    broll_paths = [
                        f for f in sorted(BROLL_DIR.iterdir())
                        if f.is_file() and f.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm", ".png", ".jpg", ".jpeg", ".webp"}
                    ]
                if broll_paths:
                    update_render_job(job_id, progress=30, stage="Composing B-roll", append_log=f"Composing {len(broll_paths)} B-roll asset(s)")
                    visual_bed, cut_times = compose_broll_track(
                        broll_paths, total_duration_s=duration_s,
                        output_path=render_job_dir / "broll_bed.mp4",
                        shot_duration_s=float(shot_duration), transition=transition_name,
                        cinematic_zoom=bool(cinematic_zoom), bg_mode=bg_mode, preset_name="draft",
                    )
                if mode == "2D Anime Avatar (Local Lip-Sync)":
                    update_render_job(job_id, progress=45, stage="Generating lip-sync", append_log=f"Generating Rhubarb lip-sync for {avatar_pack}")
                    avatar_dir = AVATARS_DIR / avatar_pack
                    if not (avatar_dir / "head_neutral.png").is_file():
                        raise RuntimeError(f"Avatar pack '{avatar_pack}' missing head_neutral.png.")
                    dialog_text = " ".join(w["word"] for w in words) if words else None
                    ls_json = generate_lipsync(voice_src, render_job_dir / "lipsync.json", transcript_path=tr_file_path, dialog_text=dialog_text)
                    lip_sync_data = json.loads(ls_json.read_text(encoding="utf-8"))

            if get_render_job(job_id).get("cancel_requested"):
                return

            update_render_job(job_id, progress=65, stage="Mixing audio", append_log="Mixing voice, BGM, and SFX")
            sfx_events = [{"path": str(sfx_staged), "time": t, "volume": float(sfx_volume)} for t in cut_times] if sfx_staged else []
            mixed_audio = render_job_dir / "mixed_voice.wav"
            mix_audio(
                voice_src, mixed_audio, music_path=music_staged, music_volume=float(music_volume),
                ducking=bool(enable_ducking), ducking_intensity=float(ducking_intensity),
                sfx_events=sfx_events, normalize_lufs=None if keep_voice_raw else -14.0,
                fade_in_s=float(fade_in_s), fade_out_s=float(fade_out_s),
            )

            safe_stem = "".join(c if c.isalnum() or c in "-_" else "_" for c in (output_name.strip() or "reel")).strip("_") or "reel"
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            out_mp4 = (EXPORT_DIR / f"{safe_stem}_{stamp}.mp4").resolve()
            ensure_not_raw_overwrite(out_mp4)

            update_render_job(job_id, progress=80, stage="Encoding final MP4", append_log=f"Rendering with {render_engine}")
            use_remotion = (render_engine.startswith("Remotion") or lip_sync_data is not None) and (target_w == 1080 and target_h == 1920)
            if use_remotion:
                render_with_remotion(
                    output_path=out_mp4, audio_path=mixed_audio, words=words, title=hook_title,
                    video_bg_path=visual_bed, avatar_dir=avatar_dir, lip_sync_data=lip_sync_data,
                    font_name=font_name, font_size=int(font_size), accent_color=accent_color,
                    text_color=text_color, caption_animation=caption_animation,
                    words_per_chunk=int(words_per_chunk), uppercase=bool(uppercase),
                    show_progress_bar=bool(show_progress), show_safe_zones=bool(show_safe_zones),
                )
            else:
                if visual_bed is None:
                    raise RuntimeError("Choose a visual source (Original Video, B-Roll, or 2D Avatar).")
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
                muxed = render_job_dir / "muxed.mp4"
                run_cmd([
                    get_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(visual_bed), "-i", str(mixed_audio),
                    "-map", "0:v", "-map", "1:a", "-shortest",
                    "-vf", f"scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2,fps={target_fps}",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", str(muxed),
                ])
                encs = detect_ffmpeg_encoders()
                chosen_preset = export_preset if (export_preset != "reel_nvenc" or encs.get("h264_nvenc")) else "reel_h264"
                render_reel(muxed, out_mp4, ass_path=ass_path if chunks else None, bg_mode=bg_mode, preset_name=chosen_preset, normalize_audio=False)

            validate_output_video(out_mp4, require_instagram_spec=(target_w == 1080 and target_h == 1920 and target_fps == 30))
            update_render_job(
                job_id, status="completed", progress=100, stage="Completed",
                output_url=f"/media/export/{out_mp4.name}", filename=out_mp4.name,
                append_log=f"DONE: {out_mp4.name}",
            )
        except Exception as exc:
            update_render_job(job_id, status="failed", stage="Failed", error=str(exc), append_log=f"ERROR: {exc}")
        finally:
            cleanup_job_dir(render_job_dir)
            _JOB_LOCK.release()

    threading.Thread(target=_bg_worker, daemon=True).start()
    return JSONResponse({"ok": True, "job": job})


# ---------------------------------------------------------------------------
# Real Timeline Editor Endpoints
# ---------------------------------------------------------------------------

class EditorTrimReq(BaseModel):
    media_path: str
    start_s: float
    end_s: float


class EditorSplitReq(BaseModel):
    media_path: str
    split_s: float


class EditorAdjustReq(BaseModel):
    media_path: str
    brightness: float = 0.0
    contrast: float = 1.0
    saturation: float = 1.0


@app.post("/api/editor/trim")
async def api_editor_trim(req: EditorTrimReq) -> JSONResponse:
    def _work() -> dict[str, Any]:
        job_dir = create_job_dir("ui_edit")
        out = job_dir / f"trimmed_{Path(req.media_path).stem}.mp4"
        rep = timeline_trim_clip(Path(req.media_path), req.start_s, req.end_s, out)
        return {"ok": True, "media_path": rep["output"], "media_url": _job_url(Path(rep["output"])), "duration_s": rep["duration_s"]}
    try:
        res = await run_in_threadpool(_work)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


@app.post("/api/editor/split")
async def api_editor_split(req: EditorSplitReq) -> JSONResponse:
    def _work() -> dict[str, Any]:
        job_dir = create_job_dir("ui_edit")
        rep = timeline_split_clip(Path(req.media_path), req.split_s, job_dir)
        return {
            "ok": True,
            "part1_url": _job_url(Path(rep["part1"]["output"])),
            "part1_path": rep["part1"]["output"],
            "part2_url": _job_url(Path(rep["part2"]["output"])),
            "part2_path": rep["part2"]["output"],
        }
    try:
        res = await run_in_threadpool(_work)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


@app.post("/api/editor/adjust")
async def api_editor_adjust(req: EditorAdjustReq) -> JSONResponse:
    def _work() -> dict[str, Any]:
        job_dir = create_job_dir("ui_edit")
        out = job_dir / f"adj_{Path(req.media_path).stem}.mp4"
        rep = timeline_apply_adjustments(Path(req.media_path), out, req.brightness, req.contrast, req.saturation)
        return {"ok": True, "media_path": rep["output"], "media_url": _job_url(Path(rep["output"])), "duration_s": rep["duration_s"]}
    try:
        res = await run_in_threadpool(_work)
        return JSONResponse(res)
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


# ---------------------------------------------------------------------------
# AI Video Generator Endpoints (Text-to-Video & Image-to-Video)
# ---------------------------------------------------------------------------

class TextToVideoReq(BaseModel):
    prompt: str
    provider: str = "local_devi_narrator"
    preset: str = "devi"
    export_format: str = "instagram_reels"


@app.post("/api/generate/text-to-video")
async def api_gen_t2v(req: TextToVideoReq) -> JSONResponse:
    if req.provider.startswith("cloud_"):
        return JSONResponse({"ok": False, "error": f"Provider '{req.provider}' requires an API key in .env."}, status_code=400)
    def _work() -> dict[str, Any]:
        if not _JOB_LOCK.acquire(blocking=False):
            return {"ok": False, "error": "Another job is running."}
        try:
            fmt = EXPORT_FORMATS.get(req.export_format, EXPORT_FORMATS["instagram_reels"])
            job_dir = create_job_dir("ui_t2v")
            out = job_dir / "t2v_output.mp4"
            rep = generate_text_to_video_local(req.prompt, out, preset=req.preset, width=fmt["width"], height=fmt["height"], fps=fmt["fps"])
            return {"ok": True, "video_path": rep["output"], "video_url": _job_url(Path(rep["output"])), "duration_s": rep["duration_s"]}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            _JOB_LOCK.release()
    res = await run_in_threadpool(_work)
    return JSONResponse(res, status_code=200 if res.get("ok") else 400)


@app.post("/api/generate/image-to-video")
async def api_gen_i2v(
    image_file: UploadFile = File(...),
    motion_style: str = Form("zoom_in"),
    duration_s: float = Form(5.0),
    provider: str = Form("local_ffmpeg_motion"),
    export_format: str = Form("instagram_reels"),
) -> JSONResponse:
    if provider.startswith("cloud_"):
        return JSONResponse({"ok": False, "error": f"Provider '{provider}' requires an API key in .env."}, status_code=400)
    def _work() -> dict[str, Any]:
        if not _JOB_LOCK.acquire(blocking=False):
            return {"ok": False, "error": "Another job is running."}
        try:
            fmt = EXPORT_FORMATS.get(export_format, EXPORT_FORMATS["instagram_reels"])
            job_dir = create_job_dir("ui_i2v")
            img_path = _save_upload(image_file, job_dir, "source_image.png")
            if not img_path:
                return {"ok": False, "error": "Upload an image first."}
            out = job_dir / "i2v_output.mp4"
            rep = generate_image_to_video(img_path, out, motion_style=motion_style, duration_s=duration_s, width=fmt["width"], height=fmt["height"], fps=fmt["fps"])
            return {"ok": True, "video_path": rep["output"], "video_url": _job_url(Path(rep["output"])), "duration_s": rep["duration_s"]}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            _JOB_LOCK.release()
    res = await run_in_threadpool(_work)
    return JSONResponse(res, status_code=200 if res.get("ok") else 400)


def _find_free_port(start: int = 7861, end: int = 7875) -> int:
    import socket

    for port in range(start, end):
        with socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM,
        ) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port

            except OSError:
                print(
                    f"Port {port} is busy or reserved; "
                    f"trying {port + 1}..."
                )

    return 7862


def launch_studio() -> None:
    import os
    import threading
    import webbrowser
    import uvicorn

    cloud_port = os.environ.get("PORT", "").strip()
    env_port = cloud_port or os.environ.get("STUDIO_PORT") or os.environ.get("GRADIO_SERVER_PORT")
    port = (
        int(env_port)
        if env_port and env_port.isdigit()
        else _find_free_port()
    )
    host = os.environ.get("HOST", "0.0.0.0" if cloud_port else "127.0.0.1")
    headless = bool(cloud_port) or os.environ.get("HEADLESS", "").strip() == "1"

    url = f"http://{host}:{port}"
    print(f"Starting Divine AI Studio on {url} ...")

    if not headless:
        threading.Timer(
            1.2,
            lambda: webbrowser.open(f"http://127.0.0.1:{port}"),
        ).start()

    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level="info",
    )


if __name__ == "__main__":
    launch_studio()
