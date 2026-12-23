"""Design studio: turns a headline and a few points into on-brand images. Offline, no AI, nothing is cut off."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

FONT = Path(__file__).parent / "assets" / "fonts" / "Inter.ttf"
SIZES = {"portrait": (1080, 1350), "square": (1080, 1080)}
STYLES = ("bold", "clean", "editorial", "night")
PAD = 96
RGB = tuple[int, int, int]


class DesignError(ValueError):
    pass


@dataclass
class Spec:
    brand: str
    primary: str
    accent: str
    headline: str
    subtitle: str = ""
    points: list[dict] = field(default_factory=list)      # {"title", "text"}; one slide each
    cta: str = ""
    footer: str = ""
    logo: Path | None = None
    style: str = "bold"
    size: str = "portrait"


def rgb(h: str) -> RGB:
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", h):
        raise DesignError("Colours must look like #1A5F4A.")
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def mix(a: RGB, b: RGB, t: float) -> RGB:
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def luminance(c: RGB) -> float:
    v = [x / 255 / 12.92 if x / 255 <= .04045 else ((x / 255 + .055) / 1.055) ** 2.4 for x in c]
    return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]


def contrast(a: RGB, b: RGB) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + .05) / (lo + .05)


def readable(c: RGB, bg: RGB, need: float = 4.5) -> RGB:
    """Shift a colour towards black or white until it is readable on bg."""
    end = max(((255, 255, 255), (12, 14, 18)), key=lambda e: contrast(e, bg))
    return next((m for i in range(21) if contrast(m := mix(c, end, i / 20), bg) >= need), end)


@lru_cache(maxsize=256)
def font(size: int, weight: int) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(FONT), size)
    f.set_variation_by_axes([min(32, max(14, size)), weight])
    return f


@lru_cache(maxsize=2048)
def _drawable(ch: str) -> bool:
    f = font(40, 400)
    return ch.isspace() or bytes(f.getmask(ch)) != bytes(f.getmask("\uffff"))


def wrap(text: str, f, width: int) -> list[str] | None:
    lines = []
    for para in text.split("\n"):
        line = ""
        for word in para.split():
            if f.getlength(word) > width:
                return None
            trial = f"{line} {word}".strip()
            if f.getlength(trial) > width:
                lines.append(line)
                line = word
            else:
                line = trial
        lines.append(line)
    return lines


class Canvas:
    def __init__(self, size: tuple[int, int], bg: RGB):
        self.im = Image.new("RGB", size, bg)
        self.d, self.bg = ImageDraw.Draw(self.im), bg
        self.w, self.h = size

    def fit(self, text: str, box: tuple[int, int, int, int], big: int, small: int, weight: int, lead: float = 1.18):
        """Largest size at which the text fits the box; an error instead of clipping."""
        bad = sorted({c for c in text if not _drawable(c)})
        if bad:
            raise DesignError(f"The design font has no character for: {' '.join(bad)}. Remove it here (captions can use it).")
        x0, y0, x1, y1 = box
        for size in range(big, small - 1, -2):
            f = font(size, weight)
            lines = wrap(text, f, x1 - x0)
            if lines and len(lines) * size * lead <= y1 - y0:
                return f, lines, round(size * lead)
        raise DesignError(f"“{text[:40]}…” is too long for this design. Shorten it.")

    def text(self, text, box, big, small, weight, color, anchor="top", align="left", lead=1.18) -> int:
        """Draw and return the y below the text."""
        f, lines, step = self.fit(text, box, big, small, weight, lead)
        x0, y0, x1, y1 = box
        total = step * len(lines)
        y = {"top": y0, "middle": y0 + (y1 - y0 - total) // 2, "bottom": y1 - total}[anchor]
        for ln in lines:
            x = x0 if align == "left" else x0 + (x1 - x0 - f.getlength(ln)) / 2
            self.d.text((x, y), ln, font=f, fill=color)
            y += step
        return y


def _palette(s: Spec) -> dict[str, RGB]:
    p, a = rgb(s.primary), rgb(s.accent)
    bg = {"bold": p, "clean": (255, 255, 255), "editorial": mix((250, 247, 241), a, .04), "night": mix((11, 13, 18), p, .10)}[s.style]
    ink = readable((255, 255, 255) if luminance(bg) < .35 else (18, 20, 26), bg, 7)
    return {"bg": bg, "ink": ink, "soft": readable(mix(ink, bg, .32), bg), "accent": readable(a if s.style in ("bold", "night") else p, bg),
            "pure": a, "primary": p, "line": mix(ink, bg, .84)}


def _backdrop(c: Canvas, s: Spec, pal: dict, n: int) -> None:
    w, h, d = c.w, c.h, c.d
    if s.style == "bold":
        tone = mix(pal["bg"], pal["ink"], .07)
        r = round(w * .46)
        cx, cy = (w, h) if n % 2 == 0 else (w, 0)
        for k, col in ((1.0, tone), (.66, mix(pal["bg"], pal["ink"], .13)), (.33, pal["pure"])):
            d.ellipse((cx - r * k, cy - r * k, cx + r * k, cy + r * k), fill=col)
    elif s.style == "clean":
        d.rectangle((0, 0, 28, h), fill=pal["primary"])
        d.rectangle((0, 0, 28, h // 5), fill=pal["pure"])
    elif s.style == "editorial":
        d.rectangle((PAD, h - 190, w - PAD, h - 188), fill=pal["line"])
        d.rectangle((PAD, 190, PAD + 120, 198), fill=pal["accent"])
    else:
        glow = Image.new("L", (w // 8, h // 8), 0)
        gd = ImageDraw.Draw(glow)
        gx, gy = (w // 8, 0) if n % 2 == 0 else (0, h // 8)
        for i in range(60, 0, -1):
            r = i * w // 8 // 62
            gd.ellipse((gx - r, gy - r, gx + r, gy + r), fill=round(125 * (1 - i / 60) ** 1.6))
        c.im.paste(Image.new("RGB", (w, h), pal["pure"]), (0, 0), glow.resize((w, h), Image.BICUBIC))


def _header(c: Canvas, s: Spec, pal: dict) -> None:
    x, y, size = PAD, 78, 76
    if s.logo:
        with Image.open(s.logo) as im:
            logo = ImageOps.contain(im.convert("RGBA"), (260, size), Image.LANCZOS)
        plate = Image.new("RGBA", (logo.width + 28, logo.height + 20), (0, 0, 0, 0))
        ImageDraw.Draw(plate).rounded_rectangle((0, 0, plate.width - 1, plate.height - 1), 16, fill=(255, 255, 255, 255))
        plate.alpha_composite(logo, (14, 10))
        c.im.paste(plate, (x, y - 10), plate)
        x += plate.width + 24
    c.text(s.brand, (x, y, c.w - PAD - 110, y + size), 32, 20, 600, pal["ink"], "middle")


def _footer(c: Canvas, s: Spec, pal: dict, i: int, total: int) -> None:
    y = c.h - 130
    if s.footer:
        c.text(s.footer, (PAD, y, c.w - PAD - 260, y + 50), 28, 18, 500, pal["soft"], "middle")
    if total > 1:
        x = c.w - PAD - total * 26 + 12
        if s.style == "bold" and i % 2 == 0:      # keep the dots off the corner shape
            x = c.w // 2
        for k in range(total):
            c.d.ellipse((x + k * 26, y + 19, x + k * 26 + 12, y + 31), fill=pal["ink"] if k == i else mix(pal["bg"], pal["ink"], .3))


def render(s: Spec) -> list[Image.Image]:
    if s.style not in STYLES or s.size not in SIZES:
        raise DesignError("Unknown style or size.")
    if not s.headline.strip():
        raise DesignError("Write a headline first.")
    points = [p for p in s.points if p.get("title", "").strip()]
    if len(points) > 8:
        raise DesignError("Use at most 8 points.")
    pal, (w, h) = _palette(s), SIZES[s.size]
    slides = ["cover", *points] + (["end"] if points and s.cta.strip() else [])
    out = []
    for i, item in enumerate(slides):
        c = Canvas((w, h), pal["bg"])
        _backdrop(c, s, pal, i)
        _header(c, s, pal)
        top, bottom, right = 230, h - 210, w - PAD
        if item == "cover":
            button = s.cta.strip() if not points else ""
            low = bottom - (130 if button else 0)
            split = low - (150 if s.subtitle.strip() else 0)
            y = c.text(s.headline.strip(), (PAD, top, right - 20, split), 124 if s.size == "portrait" else 108, 48,
                       700 if s.style != "editorial" else 600, pal["ink"], "middle" if s.style != "editorial" else "top", lead=1.1)
            if s.subtitle.strip():
                y = c.text(s.subtitle.strip(), (PAD, y + 28, right - 60, y + 150), 42, 26, 400, pal["soft"], lead=1.35)
            if button:
                _button(c, button, pal, PAD, max(y + 40, low) if s.style != "editorial" else y + 40)
        elif item == "end":
            y = c.text(s.cta.strip(), (PAD, top, right - 40, bottom - 60), 92, 44, 700, pal["ink"], "middle", lead=1.12)
            c.d.rounded_rectangle((PAD, y + 36, PAD + 140, y + 46), 5, fill=pal["accent"])
        else:
            c.text(f"{i:02d}", (PAD, top, PAD + 300, top + 130), 104, 104, 700, pal["accent"])
            title, body = item["title"].strip(), item.get("text", "").strip()
            y = c.text(title, (PAD, top + 170, right - 40, top + (470 if s.size == "portrait" else 390)), 76, 40, 700, pal["ink"], lead=1.14)
            if body:
                c.text(body, (PAD, y + 30, right - 80, bottom), 44, 28, 400, pal["soft"], lead=1.42)
        _footer(c, s, pal, i, len(slides))
        out.append(c.im)
    return out


def _button(c: Canvas, text: str, pal: dict, x: int, y: int) -> None:
    f, lines, step = c.fit(text, (x + 44, y, c.w - PAD - 44, y + 46), 36, 24, 600)
    width = f.getlength(lines[0])
    c.d.rounded_rectangle((x, y, x + width + 88, y + 92), 46, fill=pal["accent"])
    c.d.text((x + 44, y + 46), lines[0], font=f, fill=readable((255, 255, 255), pal["accent"]), anchor="lm")
