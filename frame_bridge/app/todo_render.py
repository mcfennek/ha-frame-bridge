"""Draws the to-do list onto a 3840x2160 background (hybrid mode): crisp, correctly spelled, instant."""
from __future__ import annotations

import io
import math
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

SIZE = (3840, 2160)
FONT_DIR = Path(__file__).parent / "fonts"
FONT_TEXT = FONT_DIR / "Inter-Regular.otf"
FONT_HEAD = FONT_DIR / "Inter-SemiBold.otf"
FONT_TITLE = FONT_DIR / "InterDisplay-Bold.otf"

INK = (38, 42, 50)
MUTED = (150, 146, 140)
ACCENT = (168, 92, 50)
PANEL = (250, 247, 241, 222)

MAX_ITEM_PX, MIN_ITEM_PX = 92, 34


def _font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size)


def default_background() -> Image.Image:
    """Warm paper without any AI: soft gradient plus a little grain."""
    w, h = SIZE
    small = Image.new("RGB", (w // 8, h // 8))
    px = small.load()
    for y in range(small.height):
        for x in range(small.width):
            t = (x / small.width) * 0.35 + (y / small.height) * 0.65
            px[x, y] = tuple(int(a + (b - a) * t) for a, b in zip((238, 232, 220), (208, 196, 178)))
    img = small.resize(SIZE, Image.Resampling.BICUBIC)
    noise = Image.effect_noise((w // 2, h // 2), 18).resize(SIZE).convert("RGB")
    return Image.blend(img, noise, 0.04)


def cover(img: Image.Image) -> Image.Image:
    return ImageOps.fit(img.convert("RGB"), SIZE, Image.Resampling.LANCZOS)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if draw.textlength(cand, font=font) <= width or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    # a single word wider than the column: cut it hard
    out = []
    for line in lines or [""]:
        while draw.textlength(line, font=font) > width and len(line) > 1:
            cut = len(line)
            while cut > 1 and draw.textlength(line[:cut] + "…", font=font) > width:
                cut -= 1
            out.append(line[:cut] + "…")
            line = ""
            break
        if line:
            out.append(line)
    return out


def _grid(n: int) -> tuple[int, int]:
    if n <= 4:
        return max(n, 1), 1
    rows = math.ceil(n / 4)
    return math.ceil(n / rows), rows


def _layout(draw, categories, size: int, col_w: int):
    """Height of every category block at this font size."""
    head = _font(FONT_HEAD, int(size * 1.15))
    text = _font(FONT_TEXT, size)
    line_h = int(size * 1.32)
    box = int(size * 0.78)
    text_w = col_w - box - int(size * 0.55)
    blocks = []
    for cat in categories:
        lines = []
        for item in cat["items"]:
            lines.append((item, _wrap(draw, item["text"], text, text_w)))
        h = int(size * 1.15 * 1.25) + int(size * 0.55)  # header + gap
        h += sum(len(ls) * line_h + int(size * 0.32) for _, ls in lines)
        if not cat["items"]:
            h += line_h
        blocks.append({"cat": cat, "lines": lines, "height": h})
    return head, text, line_h, box, blocks


def render(state: dict, background: Image.Image | None, now: datetime | None = None) -> bytes:
    """state: {"title", "categories": [{"name", "items": [{"text", "done"}]}]} -> 3840x2160 PNG."""
    base = cover(background) if background is not None else default_background()
    w, h = SIZE
    mx, my = 250, 170
    panel_box = (mx, my, w - mx, h - my)

    # soft shadow + translucent paper panel
    overlay = Image.new("RGBA", SIZE, (0, 0, 0, 0))
    shadow = Image.new("RGBA", SIZE, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((mx + 10, my + 24, w - mx + 10, h - my + 24), 64, fill=(0, 0, 0, 70))
    shadow = shadow.filter(ImageFilter.GaussianBlur(36))
    ImageDraw.Draw(overlay).rounded_rectangle(panel_box, 64, fill=PANEL)
    img = Image.alpha_composite(Image.alpha_composite(base.convert("RGBA"), shadow), overlay)
    draw = ImageDraw.Draw(img)

    pad = 150
    left, top, right, bottom = mx + pad, my + 120, w - mx - pad, h - my - 110

    # title and time stamp
    title_font = _font(FONT_TITLE, 150)
    title = state.get("title") or "To-do"
    while draw.textlength(title, font=title_font) > (right - left) * 0.72 and title_font.size > 70:
        title_font = _font(FONT_TITLE, title_font.size - 6)
    draw.text((left, top), title, font=title_font, fill=INK)
    stamp = (now or datetime.now().astimezone()).strftime("Stand %d.%m., %H:%M")
    sfont = _font(FONT_TEXT, 54)
    draw.text((right, top + title_font.size * 0.62), stamp, font=sfont, fill=MUTED, anchor="rs")
    rule_y = top + int(title_font.size * 1.25)
    draw.line((left, rule_y, right, rule_y), fill=(*ACCENT, 255), width=6)

    categories = [c for c in state.get("categories") or []]
    area_top = rule_y + 90
    if not categories:
        f = _font(FONT_TEXT, 90)
        draw.text(((left + right) // 2, (area_top + bottom) // 2), "Keine Aufgaben", font=f, fill=MUTED, anchor="mm")
        return _png(img)

    cols, rows = _grid(len(categories))
    gap_x, gap_y = 130, 80
    col_w = (right - left - gap_x * (cols - 1)) // cols
    avail = bottom - area_top - gap_y * (rows - 1)

    size = MAX_ITEM_PX
    while True:
        head, text, line_h, box, blocks = _layout(draw, categories, size, col_w)
        # each row is as tall as its tallest category
        row_hs = [max(b["height"] for b in blocks[r * cols:(r + 1) * cols]) for r in range(rows)]
        if sum(row_hs) <= avail or size <= MIN_ITEM_PX:
            break
        size -= 3
    if sum(row_hs) > avail:  # smallest size and still too much: share the height evenly
        row_hs = [avail // rows] * rows
    row_tops = [area_top + sum(row_hs[:r]) + gap_y * r for r in range(rows)]

    for i, b in enumerate(blocks):
        r, c = divmod(i, cols)
        x = left + c * (col_w + gap_x)
        y = row_tops[r]
        y_max = y + row_hs[r]
        cat = b["cat"]
        open_n = sum(1 for it in cat["items"] if not it["done"])
        draw.text((x, y), cat["name"], font=head, fill=ACCENT)
        count = f"{open_n}" if open_n else "✓"
        cfont = _font(FONT_HEAD, int(size * 0.8))
        draw.text((x + col_w, y + head.size * 0.8), count, font=cfont, fill=MUTED, anchor="rs")
        y += int(head.size * 1.25)
        draw.line((x, y, x + col_w, y), fill=(*MUTED, 255), width=3)
        y += int(size * 0.55)
        if not cat["items"]:
            draw.text((x, y), "–", font=text, fill=MUTED)
        for item, lines in b["lines"]:
            if y + line_h > y_max:  # does not fit even at the smallest size
                draw.text((x, y), "…", font=text, fill=MUTED)
                break
            done = item["done"]
            colour = MUTED if done else INK
            # checkbox
            by = y + int((line_h - box) / 2) - int(size * 0.06)
            draw.rounded_rectangle((x, by, x + box, by + box), int(box * 0.22),
                                   outline=(*colour, 255), width=max(3, size // 16),
                                   fill=(*ACCENT, 255) if done else None)
            if done:
                lw = max(4, size // 11)
                draw.line((x + box * 0.22, by + box * 0.52, x + box * 0.43, by + box * 0.74,
                           x + box * 0.80, by + box * 0.28), fill=(255, 255, 255, 255), width=lw, joint="curve")
            tx = x + box + int(size * 0.55)
            for line in lines:
                draw.text((tx, y), line, font=text, fill=colour)
                if done:
                    mid = y + int(size * 0.62)
                    draw.line((tx, mid, tx + draw.textlength(line, font=text), mid),
                              fill=(*colour, 255), width=max(3, size // 18))
                y += line_h
            y += int(size * 0.32)
    return _png(img)


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "PNG")
    return buf.getvalue()
