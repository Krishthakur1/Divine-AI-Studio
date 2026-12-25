"""Generate an original mature, professional Cyberpunk Female AI Assistant avatar pack.

Creates assets/avatars/aria_cyber/ (800x800 transparent RGBA PNGs, 2x supersampled):
- head_{neutral,happy,surprised,serious}.png
- eyes_closed.png (strictly bounded to eye sockets, zero cheek/bang overlap)
- mouth_{X,A,B,C,D,E,F,G,H}.png
"""

from __future__ import annotations

import argparse
from pathlib import Path
from PIL import Image, ImageDraw

OUT_SIZE = 800
SCALE = 2
SIZE = OUT_SIZE * SCALE
OUT_DIR = Path(__file__).resolve().parent.parent / "assets" / "avatars" / "aria_cyber"

SKIN = (248, 218, 200, 255)
SKIN_SHADOW = (224, 184, 166, 255)
LINE_DARK = (32, 24, 52, 255)
HAIR_BASE = (28, 22, 54, 255)
HAIR_MID = (58, 42, 108, 255)
HAIR_HIGHLIGHT = (148, 118, 255, 190)
CYAN_GLOW = (34, 211, 238, 255)
VIOLET_GLOW = (168, 85, 247, 255)


def _s(v: float) -> int:
    return int(round(v * SCALE))


def _make_canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img, "RGBA")


def _finalize(img: Image.Image) -> Image.Image:
    return img.resize((OUT_SIZE, OUT_SIZE), Image.Resampling.LANCZOS)


def draw_cyber_head(emotion: str) -> Image.Image:
    img, d = _make_canvas()

    # Subtle cyberpunk aura behind silhouette
    d.ellipse([_s(110), _s(120), _s(690), _s(700)], fill=(124, 58, 237, 26))
    d.ellipse([_s(155), _s(165), _s(645), _s(655)], outline=(34, 211, 238, 70), width=_s(3))

    # Back hair (sleek mature asymmetric bob)
    d.rounded_rectangle([_s(195), _s(115), _s(605), _s(545)], radius=_s(165), fill=HAIR_BASE)
    d.polygon([(_s(200), _s(380)), (_s(175), _s(565)), (_s(275), _s(520))], fill=HAIR_BASE)
    d.polygon([(_s(600), _s(380)), (_s(625), _s(565)), (_s(525), _s(520))], fill=HAIR_BASE)

    # Professional cyberpunk jacket / high-collar blazer
    d.rounded_rectangle([_s(155), _s(565), _s(645), _s(830)], radius=_s(120), fill=(20, 22, 38, 255), outline=(66, 56, 112, 255), width=_s(4))
    # Inner cyber turtleneck
    d.polygon([(_s(300), _s(565)), (_s(400), _s(700)), (_s(500), _s(565))], fill=(14, 15, 26, 255))
    # Lapels with neon cyan & violet piping
    d.polygon([(_s(280), _s(565)), (_s(350), _s(710)), (_s(310), _s(740)), (_s(230), _s(600))], fill=(32, 34, 58, 255))
    d.polygon([(_s(520), _s(565)), (_s(450), _s(710)), (_s(490), _s(740)), (_s(570), _s(600))], fill=(32, 34, 58, 255))
    d.line([(_s(282), _s(568)), (_s(350), _s(708))], fill=CYAN_GLOW, width=_s(4))
    d.line([(_s(518), _s(568)), (_s(450), _s(708))], fill=VIOLET_GLOW, width=_s(4))
    # Core chest indicator
    d.ellipse([_s(390), _s(725), _s(410), _s(745)], fill=CYAN_GLOW)

    # Neck & chin shadow
    d.rectangle([_s(362), _s(490), _s(438), _s(595)], fill=SKIN)
    d.pieslice([_s(362), _s(468), _s(438), _s(545)], start=0, end=180, fill=SKIN_SHADOW)

    # Ears + futuristic cyber headset / comms earpiece
    d.ellipse([_s(234), _s(334), _s(272), _s(402)], fill=SKIN, outline=LINE_DARK, width=_s(3))
    d.ellipse([_s(528), _s(334), _s(566), _s(402)], fill=SKIN, outline=LINE_DARK, width=_s(3))
    # Cyber comms unit on left ear
    d.rounded_rectangle([_s(218), _s(332), _s(254), _s(404)], radius=_s(12), fill=(24, 28, 48, 255), outline=CYAN_GLOW, width=_s(3))
    d.line([(_s(226), _s(352)), (_s(226), _s(384))], fill=VIOLET_GLOW, width=_s(4))
    d.line([(_s(236), _s(400)), (_s(295), _s(446))], fill=(46, 52, 82, 255), width=_s(4))
    d.ellipse([_s(292), _s(442), _s(302), _s(452)], fill=CYAN_GLOW)

    # Mature anime jawline (slimmer, defined chin)
    face_pts = [
        (_s(262), _s(236)), (_s(538), _s(236)), (_s(536), _s(376)),
        (_s(506), _s(452)), (_s(436), _s(508)), (_s(400), _s(518)),
        (_s(364), _s(508)), (_s(294), _s(452)), (_s(264), _s(376)),
    ]
    d.polygon(face_pts, fill=SKIN)
    d.line(face_pts[2:], fill=(112, 82, 78, 190), width=_s(3))

    # Subtle cheek tint (strictly below eye socket)
    blush = (248, 174, 178, 140) if emotion == "happy" else (246, 186, 182, 90)
    d.ellipse([_s(290), _s(398), _s(338), _s(418)], fill=blush)
    d.ellipse([_s(462), _s(398), _s(510), _s(418)], fill=blush)

    # Mature almond anime eyes (eye_y=338, bounded within [cx-38..cx+38, 306..370])
    eye_y = 338
    ry = 32 if emotion == "surprised" else (24 if emotion == "serious" else 28)
    for cx in (334, 466):
        # Sclera
        d.ellipse([_s(cx - 38), _s(eye_y - ry), _s(cx + 38), _s(eye_y + ry)], fill=(252, 253, 255, 255))
        # Deep violet-to-cyan iris
        d.ellipse([_s(cx - 22), _s(eye_y - ry + 3), _s(cx + 22), _s(eye_y + ry - 2)], fill=(96, 54, 196, 255))
        d.ellipse([_s(cx - 16), _s(eye_y - 4), _s(cx + 16), _s(eye_y + ry - 5)], fill=(56, 189, 248, 255))
        # Pupil
        pr = 8 if emotion == "surprised" else 10
        d.ellipse([_s(cx - pr), _s(eye_y - pr), _s(cx + pr), _s(eye_y + pr)], fill=(18, 16, 40, 255))
        # Crisp anime catchlights
        d.ellipse([_s(cx - 14), _s(eye_y - 16), _s(cx - 3), _s(eye_y - 5)], fill=(255, 255, 255, 255))
        d.ellipse([_s(cx + 6), _s(eye_y + 6), _s(cx + 13), _s(eye_y + 13)], fill=(255, 255, 255, 230))
        # Sleek winged upper eyelash
        d.arc([_s(cx - 42), _s(eye_y - ry - 3), _s(cx + 42), _s(eye_y + ry)], start=190, end=350, fill=LINE_DARK, width=_s(8))
        # Subtle lower lash line
        d.arc([_s(cx - 32), _s(eye_y - ry + 4), _s(cx + 32), _s(eye_y + ry + 2)], start=25, end=155, fill=(90, 72, 108, 150), width=_s(2))

    # Expressive eyebrows (kept above y=296 so eyes_closed never overlaps)
    if emotion == "happy":
        d.arc([_s(292), _s(272), _s(374), _s(302)], start=200, end=340, fill=HAIR_BASE, width=_s(5))
        d.arc([_s(426), _s(272), _s(508), _s(302)], start=200, end=340, fill=HAIR_BASE, width=_s(5))
    elif emotion == "surprised":
        d.arc([_s(292), _s(258), _s(374), _s(290)], start=195, end=345, fill=HAIR_BASE, width=_s(5))
        d.arc([_s(426), _s(258), _s(508), _s(290)], start=195, end=345, fill=HAIR_BASE, width=_s(5))
    elif emotion == "serious":
        d.line([(_s(294), _s(282)), (_s(370), _s(294))], fill=HAIR_BASE, width=_s(6))
        d.line([(_s(506), _s(282)), (_s(430), _s(294))], fill=HAIR_BASE, width=_s(6))
    else:
        d.line([(_s(294), _s(286)), (_s(372), _s(282))], fill=HAIR_BASE, width=_s(5))
        d.line([(_s(428), _s(282)), (_s(506), _s(286))], fill=HAIR_BASE, width=_s(5))

    # Refined anime nose
    d.line([(_s(400), _s(382)), (_s(396), _s(400)), (_s(403), _s(403))], fill=(192, 146, 132, 220), width=_s(3))

    # Sleek parted cyberpunk bangs (kept above y=282 over eyes so blink patch never touches hair)
    d.pieslice([_s(200), _s(112), _s(600), _s(310)], start=180, end=360, fill=HAIR_BASE)
    side_strands = [
        [(_s(204), _s(210)), (_s(236), _s(430)), (_s(272), _s(240))],
        [(_s(596), _s(210)), (_s(564), _s(430)), (_s(528), _s(240))],
        [(_s(260), _s(190)), (_s(310), _s(272)), (_s(358), _s(200))],
        [(_s(348), _s(185)), (_s(398), _s(268)), (_s(446), _s(195))],
        [(_s(438), _s(190)), (_s(488), _s(272)), (_s(538), _s(200))],
    ]
    for strand in side_strands:
        d.polygon(strand, fill=HAIR_BASE)

    # Cyber hair highlight & cyan hair-clip accent
    d.arc([_s(255), _s(154), _s(545), _s(270)], start=205, end=335, fill=HAIR_HIGHLIGHT, width=_s(9))
    d.rounded_rectangle([_s(494), _s(232), _s(534), _s(244)], radius=_s(4), fill=CYAN_GLOW)

    return _finalize(img)


def draw_cyber_eyes_closed() -> Image.Image:
    img, d = _make_canvas()
    # Strictly bounded to the eye socket (eye_y=338, max ry=32 -> y=306..370)
    # Never touches bangs (y<=272), eyebrows (y<=294), or cheek blush (y>=398).
    eye_y = 338
    for cx in (334, 466):
        d.ellipse([_s(cx - 43), _s(eye_y - 36), _s(cx + 43), _s(eye_y + 36)], fill=SKIN)
        d.arc([_s(cx - 36), _s(eye_y - 8), _s(cx + 36), _s(eye_y + 20)], start=15, end=165, fill=LINE_DARK, width=_s(7))
    return _finalize(img)


def draw_cyber_mouth(shape: str) -> Image.Image:
    img, d = _make_canvas()
    cx, cy = 400, 454
    outline = (112, 46, 60, 255)
    inside = (162, 54, 74, 255)
    tongue = (238, 128, 142, 255)

    if shape == "X":
        d.arc([_s(cx - 24), _s(cy - 8), _s(cx + 24), _s(cy + 14)], start=15, end=165, fill=outline, width=_s(5))
    elif shape == "A":
        d.line([(_s(cx - 28), _s(cy + 2)), (_s(cx + 28), _s(cy + 2))], fill=outline, width=_s(5))
    elif shape == "B":
        d.rounded_rectangle([_s(cx - 30), _s(cy - 9), _s(cx + 30), _s(cy + 10)], radius=_s(9), fill=inside, outline=outline, width=_s(4))
        d.rectangle([_s(cx - 24), _s(cy - 6), _s(cx + 24), _s(cy - 1)], fill=(255, 255, 255, 255))
    elif shape == "C":
        d.rounded_rectangle([_s(cx - 32), _s(cy - 15), _s(cx + 32), _s(cy + 19)], radius=_s(15), fill=inside, outline=outline, width=_s(4))
        d.ellipse([_s(cx - 19), _s(cy + 2), _s(cx + 19), _s(cy + 17)], fill=tongue)
        d.rectangle([_s(cx - 24), _s(cy - 12), _s(cx + 24), _s(cy - 4)], fill=(255, 255, 255, 255))
    elif shape == "D":
        d.pieslice([_s(cx - 36), _s(cy - 22), _s(cx + 36), _s(cy + 30)], start=0, end=180, fill=inside, outline=outline, width=_s(4))
        d.ellipse([_s(cx - 22), _s(cy + 6), _s(cx + 22), _s(cy + 27)], fill=tongue)
        d.rectangle([_s(cx - 28), _s(cy - 2), _s(cx + 28), _s(cy + 4)], fill=(255, 255, 255, 255))
    elif shape == "E":
        d.ellipse([_s(cx - 19), _s(cy - 17), _s(cx + 19), _s(cy + 20)], fill=inside, outline=outline, width=_s(4))
        d.ellipse([_s(cx - 10), _s(cy + 4), _s(cx + 10), _s(cy + 17)], fill=tongue)
    elif shape == "F":
        d.ellipse([_s(cx - 12), _s(cy - 12), _s(cx + 12), _s(cy + 14)], fill=inside, outline=outline, width=_s(4))
    elif shape == "G":
        d.rounded_rectangle([_s(cx - 28), _s(cy - 8), _s(cx + 28), _s(cy + 10)], radius=_s(8), fill=(255, 255, 255, 255), outline=outline, width=_s(4))
        d.line([(_s(cx - 24), _s(cy + 4)), (_s(cx + 24), _s(cy + 4))], fill=outline, width=_s(3))
    elif shape == "H":
        d.rounded_rectangle([_s(cx - 30), _s(cy - 14), _s(cx + 30), _s(cy + 18)], radius=_s(12), fill=inside, outline=outline, width=_s(4))
        d.ellipse([_s(cx - 16), _s(cy - 3), _s(cx + 16), _s(cy + 14)], fill=tongue)

    return _finalize(img)


def generate_cyber_avatar(out_dir: Path = OUT_DIR, force: bool = False) -> Path:
    if out_dir.exists() and any(out_dir.glob("*.png")) and not force:
        raise FileExistsError(
            f"Avatar directory already contains PNG assets ({out_dir}). "
            "Pass force=True or --force to overwrite."
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    for emotion in ("neutral", "happy", "surprised", "serious"):
        draw_cyber_head(emotion).save(out_dir / f"head_{emotion}.png")
    draw_cyber_eyes_closed().save(out_dir / "eyes_closed.png")
    for shape in ("X", "A", "B", "C", "D", "E", "F", "G", "H"):
        draw_cyber_mouth(shape).save(out_dir / f"mouth_{shape}.png")
    return out_dir


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate Cyberpunk Female AI Assistant avatar pack.")
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    parser.add_argument("--force", action="store_true", help="Overwrite existing PNG files.")
    args = parser.parse_args()
    p = generate_cyber_avatar(out_dir=args.out, force=args.force)
    print(f"Generated cyberpunk AI avatar sprite pack in: {p}")
