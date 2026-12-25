"""Inspect media files (resolution, FPS, duration, codecs, and optional LUFS loudness)."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from media_utils import RAW_DIR, get_ffmpeg, probe_media


def parse_fps(rate_str: str) -> float:
    if not rate_str or rate_str == "0/0":
        return 0.0
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        return float(num) / float(den) if float(den) else 0.0
    return float(rate_str)


def measure_loudness(path: Path) -> dict[str, float] | None:
    cmd = [
        get_ffmpeg(),
        "-hide_banner",
        "-i",
        str(path),
        "-af",
        "ebur128=framelog=verbose",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, text=True, encoding="utf-8", errors="replace", capture_output=True)
    text = proc.stderr
    i_match = re.search(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", text)
    lra_match = re.search(r"LRA:\s*(\d+(?:\.\d+)?)\s*LU", text)
    tp_match = re.search(r"Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS", text)
    if not i_match:
        return None
    return {
        "integrated_lufs": float(i_match.group(1)),
        "lra_lu": float(lra_match.group(1)) if lra_match else 0.0,
        "true_peak_dbfs": float(tp_match.group(1)) if tp_match else 0.0,
    }


def summarize(path: Path, loudness: bool = False) -> dict:
    info = probe_media(path)
    fmt = info.get("format", {})
    streams = info.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)

    summary = {
        "file": str(path),
        "duration_s": round(float(fmt.get("duration", 0.0)), 3),
        "size_mb": round(int(fmt.get("size", 0)) / (1024 * 1024), 2),
        "video": {
            "codec": v.get("codec_name"),
            "width": v.get("width"),
            "height": v.get("height"),
            "fps": round(parse_fps(v.get("r_frame_rate", "0/0")), 3),
            "pix_fmt": v.get("pix_fmt"),
        } if v else None,
        "audio": {
            "codec": a.get("codec_name"),
            "sample_rate": int(a.get("sample_rate", 0)),
            "channels": a.get("channels"),
        } if a else None,
    }
    if loudness and a:
        summary["loudness"] = measure_loudness(path)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect video/audio files with ffprobe.")
    parser.add_argument("files", nargs="*", help="Media paths (defaults to all files in Raw/).")
    parser.add_argument("--loudness", action="store_true", help="Measure integrated LUFS loudness.")
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    args = parser.parse_args()

    paths: list[Path] = []
    if args.files:
        paths = [Path(f) for f in args.files]
    elif RAW_DIR.exists():
        paths = sorted(p for p in RAW_DIR.iterdir() if p.is_file() and p.name != ".gitkeep")

    if not paths:
        print("No media files found. Drop clips in Raw/ or pass a path.")
        return

    results = [summarize(p, loudness=args.loudness) for p in paths]
    if args.json:
        print(json.dumps(results, indent=2))
        return

    for item in results:
        print(f"\nFile: {item['file']} ({item['size_mb']} MB, {item['duration_s']}s)")
        if item["video"]:
            v = item["video"]
            print(f"  Video: {v['width']}x{v['height']} @ {v['fps']} fps | {v['codec']} ({v['pix_fmt']})")
        if item["audio"]:
            a = item["audio"]
            print(f"  Audio: {a['codec']} | {a['sample_rate']} Hz | {a['channels']} ch")
        if item.get("loudness"):
            ld = item["loudness"]
            print(f"  Loudness: {ld['integrated_lufs']} LUFS | LRA {ld['lra_lu']} LU | Peak {ld['true_peak_dbfs']} dBFS")


if __name__ == "__main__":
    main()
