"""Generate a crisp starter anime-style 2D avatar sprite pack (transparent PNG layers).

Creates assets/avatars/demo/ containing:
- head_{neutral,happy,surprised,serious}.png  (base portrait with eyes open)
- eyes_closed.png                             (blink overlay)
- mouth_{X,A,B,C,D,E,F,G,H}.png              (Rhubarb Lip Sync viseme shapes)

You can replace these files with your own custom anime PNG layers (same 800x800 canvas size)
to immediately animate any character locally with zero GPU usage!
"""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw

SIZE = 800
OUT_DIR = Path(__file__).resolve().parent.parent / "assets" / "avatars" / "demo"


def make_canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img, "RGBA")


def draw_anime_base(emotion: str) -> Image.Image:
    img, d = make_canvas()

    # Soft studio glow behind shoulders
    d.ellipse([100, 120, 700, 720], fill=(102, 126, 234, 38))

    # Shoulders / stylized hoodie
    d.rounded_rectangle([160, 560, 640, 820], radius=130, fill=(38, 43, 68, 255))
    # Collar / hoodie accent
    d.polygon([(310, 560), (400, 650), (490, 560)], fill=(24, 28, 46, 255))
    d.line([(360, 595), (360, 690)], fill=(255, 212, 0, 255), width=7)
    d.line([(440, 595), (440, 690)], fill=(255, 212, 0, 255), width=7)

    # Back hair silhouette
    d.rounded_rectangle([195, 130, 605, 565], radius=175, fill=(30, 34, 58, 255))
    # Neck + shadow
    d.rectangle([356, 488, 444, 595], fill=(245, 206, 182, 255))
    d.pieslice([356, 470, 444, 540], start=0, end=180, fill=(219, 173, 148, 255))

    # Ears
    d.ellipse([212, 330, 266, 408], fill=(245, 206, 182, 255), outline=(92, 62, 54, 255), width=4)
    d.ellipse([534, 330, 588, 408], fill=(245, 206, 182, 255), outline=(92, 62, 54, 255), width=4)

    # Face (soft anime chin shape)
    face_pts = [
        (246, 240), (554, 240), (554, 385), (528, 455),
        (445, 515), (400, 526), (355, 515), (272, 455), (246, 385),
    ]
    d.polygon(face_pts, fill=(255, 224, 202, 255))
    d.line(face_pts[2:], fill=(92, 62, 54, 180), width=4)

    # Cheek blush (pastel pink blended cleanly onto skin tone)
    blush_color = (255, 168, 168, 255) if emotion == "happy" else (255, 190, 182, 255)
    d.ellipse([274, 398, 326, 422], fill=blush_color)
    d.ellipse([474, 398, 526, 422], fill=blush_color)

    # Eyes (large anime style)
    eye_y = 335
    for cx in (328, 472):
        # Sclera
        ry = 44 if emotion == "surprised" else (34 if emotion == "serious" else 38)
        d.ellipse([cx - 42, eye_y - ry, cx + 42, eye_y + ry], fill=(255, 255, 255, 255))
        # Iris gradient feel
        d.ellipse([cx - 26, eye_y - ry + 6, cx + 26, eye_y + ry - 4], fill=(64, 122, 232, 255))
        d.ellipse([cx - 19, eye_y - 12, cx + 19, eye_y + 24], fill=(116, 179, 255, 255))
        # Pupil
        pr = 10 if emotion == "surprised" else 13
        d.ellipse([cx - pr, eye_y - pr, cx + pr, eye_y + pr], fill=(22, 28, 56, 255))
        # Highlights
        d.ellipse([cx - 18, eye_y - 22, cx - 2, eye_y - 6], fill=(255, 255, 255, 255))
        d.ellipse([cx + 8, eye_y + 8, cx + 18, eye_y + 18], fill=(255, 255, 255, 220))
        # Upper lash line
        d.arc([cx - 46, eye_y - ry - 4, cx + 46, eye_y + ry], start=195, end=345, fill=(28, 28, 44, 255), width=11)

    # Eyebrows per expression
    if emotion == "happy":
        d.arc([284, 258, 372, 304], start=200, end=340, fill=(36, 38, 62, 255), width=8)
        d.arc([428, 258, 516, 304], start=200, end=340, fill=(36, 38, 62, 255), width=8)
    elif emotion == "surprised":
        d.arc([282, 240, 372, 286], start=195, end=345, fill=(36, 38, 62, 255), width=8)
        d.arc([428, 240, 518, 286], start=195, end=345, fill=(36, 38, 62, 255), width=8)
    elif emotion == "serious":
        d.line([(286, 280), (366, 296)], fill=(36, 38, 62, 255), width=10)
        d.line([(514, 280), (434, 296)], fill=(36, 38, 62, 255), width=10)
    else:
        d.line([(288, 284), (368, 276)], fill=(36, 38, 62, 255), width=8)
        d.line([(432, 276), (512, 284)], fill=(36, 38, 62, 255), width=8)

    # Subtle anime nose
    d.line([(400, 386), (394, 404), (404, 408)], fill=(196, 148, 128, 255), width=4)

    # Front spiky bangs + highlight streak
    bangs_fill = (36, 42, 72, 255)
    d.pieslice([198, 118, 602, 345], start=180, end=360, fill=bangs_fill)
    spikes = [
        [(210, 220), (242, 336), (290, 232)],
        [(262, 210), (318, 305), (364, 216)],
        [(330, 200), (394, 296), (438, 210)],
        [(412, 205), (468, 302), (516, 214)],
        [(486, 215), (542, 336), (590, 220)],
    ]
    for sp in spikes:
        d.polygon(sp, fill=bangs_fill)
    # Glossy hair highlight arc
    d.arc([255, 162, 545, 290], start=205, end=335, fill=(120, 152, 255, 140), width=12)

    return img


def draw_eyes_closed() -> Image.Image:
    img, d = make_canvas()
    # Cover only the open eye socket (eye_y=335, max ry=44 -> y=291..379),
    # staying strictly below bangs/eyebrows and above cheek blush.
    eye_y = 335
    for cx in (328, 472):
        d.ellipse([cx - 45, eye_y - 42, cx + 45, eye_y + 42], fill=(255, 224, 202, 255))
        d.arc([cx - 40, eye_y - 10, cx + 40, eye_y + 24], start=15, end=165, fill=(36, 32, 48, 255), width=9)
    return img


def draw_mouth(shape: str) -> Image.Image:
    """Rhubarb visemes: X (rest), A (closed P/B/M), B (narrow), C (open), D (wide open), E (rounded O), F (puckered), G (F/V), H (L)."""
    img, d = make_canvas()
    cx, cy = 400, 456
    outline = (92, 42, 48, 255)
    inside = (165, 58, 72, 255)
    tongue = (242, 128, 138, 255)

    if shape == "X":
        d.arc([cx - 28, cy - 10, cx + 28, cy + 16], start=15, end=165, fill=outline, width=6)
    elif shape == "A":
        d.line([(cx - 32, cy + 2), (cx + 32, cy + 2)], fill=outline, width=7)
    elif shape == "B":
        d.rounded_rectangle([cx - 34, cy - 10, cx + 34, cy + 12], radius=10, fill=inside, outline=outline, width=5)
        d.rectangle([cx - 28, cy - 7, cx + 28, cy - 1], fill=(255, 255, 255, 255))
    elif shape == "C":
        d.rounded_rectangle([cx - 36, cy - 18, cx + 36, cy + 22], radius=18, fill=inside, outline=outline, width=5)
        d.ellipse([cx - 22, cy + 2, cx + 22, cy + 20], fill=tongue)
        d.rectangle([cx - 28, cy - 14, cx + 28, cy - 5], fill=(255, 255, 255, 255))
    elif shape == "D":
        d.pieslice([cx - 42, cy - 26, cx + 42, cy + 36], start=0, end=180, fill=inside, outline=outline, width=5)
        d.ellipse([cx - 26, cy + 6, cx + 26, cy + 32], fill=tongue)
        d.rectangle([cx - 32, cy - 2, cx + 32, cy + 5], fill=(255, 255, 255, 255))
    elif shape == "E":
        d.ellipse([cx - 22, cy - 20, cx + 22, cy + 24], fill=inside, outline=outline, width=5)
        d.ellipse([cx - 12, cy + 4, cx + 12, cy + 20], fill=tongue)
    elif shape == "F":
        d.ellipse([cx - 14, cy - 14, cx + 14, cy + 16], fill=inside, outline=outline, width=5)
    elif shape == "G":
        d.rounded_rectangle([cx - 32, cy - 9, cx + 32, cy + 12], radius=9, fill=(255, 255, 255, 255), outline=outline, width=5)
        d.line([(cx - 28, cy + 5), (cx + 28, cy + 5)], fill=outline, width=4)
    elif shape == "H":
        d.rounded_rectangle([cx - 34, cy - 16, cx + 34, cy + 20], radius=14, fill=inside, outline=outline, width=5)
        d.ellipse([cx - 18, cy - 4, cx + 18, cy + 16], fill=tongue)

    return img


def generate_demo_avatar(out_dir: Path = OUT_DIR, force: bool = False) -> Path:
    if out_dir.exists() and any(out_dir.glob("*.png")) and not force:
        raise FileExistsError(
            f"Avatar directory already contains PNG assets ({out_dir}). "
            "Pass force=True or --force to overwrite."
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    for emotion in ("neutral", "happy", "surprised", "serious"):
        draw_anime_base(emotion).save(out_dir / f"head_{emotion}.png")
    draw_eyes_closed().save(out_dir / "eyes_closed.png")
    for shape in ("X", "A", "B", "C", "D", "E", "F", "G", "H"):
        draw_mouth(shape).save(out_dir / f"mouth_{shape}.png")
    return out_dir


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Generate starter demo anime avatar sprite pack.")
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    parser.add_argument("--force", action="store_true", help="Overwrite existing PNG files.")
    args = parser.parse_args()
    p = generate_demo_avatar(out_dir=args.out, force=args.force)
    print(f"Generated demo anime avatar sprite pack in: {p}")
