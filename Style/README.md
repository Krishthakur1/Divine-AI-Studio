# Style Folder

Keep all reusable branding and visual settings for your Reels here:

- `reel_style.json` — Canvas dimensions (1080×1920, 9:16), safe zones, caption font/colors/sizing, silence-trim sensitivity, and audio loudness target (`-14 LUFS`).
- `export_presets.json` — FFmpeg encoding presets (`reel_h264`, `reel_nvenc`, `draft`, `master`).

## Optional Assets You Can Drop Here

- **Fonts (`.ttf` / `.otf`)** — Place custom fonts in `Style/fonts/` and reference their family name in `reel_style.json`.
- **LUTs (`.cube`)** — Place a color-grading LUT here and set `"color_lut": "Style/my_lut.cube"` in `reel_style.json`.
- **Watermark / Logo (`.png`)** — Transparent PNG logo for overlays in Remotion or FFmpeg.
- **Music / SFX** — Royalty-free background tracks or sound effects.

### Background Modes (`canvas.background_mode`)

- `"crop"` — Scales to fill 1080×1920 and center-crops (best for vertical or centered shots).
- `"blur"` — Fits the full clip inside 1080×1920 over a softly blurred background (best for 16:9 landscape footage).
