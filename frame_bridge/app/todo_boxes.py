"""Checkboxes in a picture of a list: find them, put them in reading order, draw ticks. No AI involved."""
from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageDraw

TICK_COLOUR = (32, 110, 60)
REF_WIDTH = 1672  # sizes below were tuned on a picture of this width


def _cv2():
    import cv2  # heavy import, only when a picture of a list is used

    return cv2


def _card_rects(rgb: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Large framed areas (cards, boxes around a section) – candidates for the card a checkbox sits in."""
    cv2 = _cv2()
    H, W = rgb.shape[:2]
    edges = cv2.Canny(cv2.GaussianBlur(rgb, (5, 5), 0), 40, 120)
    edges = cv2.dilate(edges, np.ones((5, 5), np.uint8), iterations=2)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    out = set()
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        if 0.12 * W < w < 0.9 * W and 0.18 * H < h < 0.9 * H:
            out.add((x, y, w, h))
    return list(out)


def find_boxes(png: bytes) -> list[list[int]]:
    """[x, y, w, h, card] of every empty square checkbox in reading order, in pixels of the picture.
    card numbers the section (card) the box belongs to, also in reading order."""
    cv2 = _cv2()
    rgb = np.array(Image.open(io.BytesIO(png)).convert("RGB"))
    img = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    scale = max(img.shape) / REF_WIDTH
    if scale > 1.6 or scale < 0.6:  # work on a normalised size, map back afterwards
        f = 1 / scale
        img = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
    else:
        f = 1.0
    th = cv2.adaptiveThreshold(img, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 10)
    lo, hi = 18, 48
    contours, _ = cv2.findContours(th, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    cand = []
    for c in contours:
        x, y, bw, bh = cv2.boundingRect(c)
        if not (lo <= bw <= hi and lo <= bh <= hi and 0.75 < bw / bh < 1.33):
            continue
        b = max(2, int(min(bw, bh) * 0.14))
        roi = th[y:y + bh, x:x + bw] > 0
        sides = [roi[:b, :].any(0).mean(), roi[-b:, :].any(0).mean(), roi[:, :b].any(1).mean(), roi[:, -b:].any(1).mean()]
        inner = roi[b + 2:-b - 2, b + 2:-b - 2]
        cs = max(2, int(min(bw, bh) * 0.22))
        corners = [roi[:cs, :cs].any(), roi[:cs, -cs:].any(), roi[-cs:, :cs].any(), roi[-cs:, -cs:].any()]
        if min(sides) > 0.85 and all(corners) and inner.size and inner.mean() < 0.04:
            cand.append((x, y, bw, bh))

    # nested contours of one thick box: keep the outer one
    cand.sort(key=lambda r: -r[2] * r[3])
    boxes: list[tuple[int, int, int, int]] = []
    for r in cand:
        cx, cy = r[0] + r[2] / 2, r[1] + r[3] / 2
        if not any(d[0] <= cx <= d[0] + d[2] and d[1] <= cy <= d[1] + d[3] for d in boxes):
            boxes.append(r)

    out = []
    H, W = th.shape
    for x, y, bw, bh in boxes:
        m = max(2, bh // 6)
        limit = int(bw * 0.5)

        def dark_col(cx, y=y, bh=bh, m=m):
            return 0 <= cx < W and (th[y + m:y + bh - m, cx] > 0).mean() > 0.5

        def dark_row(cy, x=x, bw=bw, m=m):
            return 0 <= cy < H and (th[cy, x + m:x + bw - m] > 0).mean() > 0.5

        # a thick stroke may only yield the inner contour: grow over the stroke to the outer edge
        for _ in range(limit):
            if not dark_col(x - 1):
                break
            x -= 1
            bw += 1
        for _ in range(limit):
            if not dark_col(x + bw):
                break
            bw += 1
        for _ in range(limit):
            if not dark_row(y - 1, x=x, bw=bw):
                break
            y -= 1
            bh += 1
        for _ in range(limit):
            if not dark_row(y + bh, x=x, bw=bw):
                break
            bh += 1
        # a checkbox stands apart: nothing written directly left or right of it (unlike an "o" or a "0")
        gap = max(3, int(bw * 0.3))
        m = max(2, bh // 6)
        left = th[y + m:y + bh - m, max(0, x - gap):max(0, x - 2)]
        right = th[y + m:y + bh - m, x + bw + 2:x + bw + gap]
        if (left.size == 0 or (left > 0).mean() < 0.04) and (right.size == 0 or (right > 0).mean() < 0.04):
            out.append([round(v / f) for v in (x, y, bw, bh)])
    return _order(out, _card_rects(rgb))


def _order(boxes: list[list[int]], rects: list[tuple[int, int, int, int]]) -> list[list[int]]:
    """Puts boxes into cards and reading order. A box belongs to the smallest framed area around it;
    boxes without a frame are grouped by their common left edge."""
    def frame_of(b):
        x, y, w, h = b[:4]
        inside = [r for r in rects if r[0] <= x and r[1] <= y and r[0] + r[2] >= x + w and r[1] + r[3] >= y + h]
        return min(inside, key=lambda r: r[2] * r[3]) if inside else None

    framed: dict[tuple, list[list[int]]] = {}
    loose = []
    for b in boxes:
        r = frame_of(b)
        if r is None:
            loose.append(b)
        else:
            framed.setdefault(r, []).append(b)
    groups = [(r, sorted(bs, key=lambda b: b[1])) for r, bs in framed.items()]
    for card in _heuristic_cards(loose):
        x0, y0 = min(b[0] for b in card), min(b[1] for b in card)
        groups.append(((x0, y0, 1, max(b[1] + b[3] for b in card) - y0), card))
    # rows of cards: a card starts a new row when its top lies below the middle of the current row's first card
    groups.sort(key=lambda g: (g[0][1], g[0][0]))
    rows: list[list] = []
    for g in groups:
        if rows and g[0][1] < rows[-1][0][0][1] + rows[-1][0][0][3] / 2:
            rows[-1].append(g)
        else:
            rows.append([g])
    out = []
    for n, g in enumerate(g for row in rows for g in sorted(row, key=lambda g: g[0][0])):
        out += [[*b[:4], n] for b in g[1]]
    return out


def _heuristic_cards(boxes: list[list[int]]) -> list[list[list[int]]]:
    """Boxes underneath each other at the same left edge form one card (one category)."""
    cards: list[list[list[int]]] = []
    for b in sorted(boxes, key=lambda r: (r[0], r[1])):
        for c in cards:
            last = c[-1]
            if abs(b[0] - last[0]) <= max(12, b[2] * 0.5) and 0 < b[1] - last[1] < b[3] * 4.5:
                c.append(b)
                break
        else:
            cards.append([b])
    for c in cards:
        c.sort(key=lambda r: r[1])
    return cards


def card_groups(boxes: list[list]) -> list[list[int]]:
    """Indices of the boxes per card, cards in reading order (boxes come ordered from find_boxes)."""
    groups: dict[int, list[int]] = {}
    for i, b in enumerate(boxes):
        groups.setdefault(b[4] if len(b) > 4 else 0, []).append(i)
    return [groups[k] for k in sorted(groups)]


def card_sizes(boxes: list[list]) -> list[int]:
    return [len(g) for g in card_groups(boxes)]


def assign(categories: list[dict], boxes: list[list]) -> None:
    """Writes item['box'] = index into boxes, card by card.

    Entries already ticked in the picture have no empty box any more, and a card whose entries are all
    ticked has no empty box at all, so the open entries are matched first."""
    for c in categories:
        for it in c["items"]:
            it.pop("box", None)
    groups = card_groups(boxes)

    def fill(items: list[dict], idx: list[int]) -> None:
        for it, i in zip(items, idx):
            it["box"] = i

    with_open = [c for c in categories if any(not it["done"] for it in c["items"])]
    for cats in (with_open, categories):
        if len(cats) == len(groups):
            for c, idx in zip(cats, groups):
                open_items = [it for it in c["items"] if not it["done"]]
                fill(open_items if len(open_items) == len(idx) or len(c["items"]) != len(idx) else c["items"], idx)
            return
    # sections do not match the cards: plain order of the open entries
    flat_open = [it for c in categories for it in c["items"] if not it["done"]]
    flat_all = [it for c in categories for it in c["items"]]
    fill(flat_open if len(flat_open) == len(boxes) or len(flat_all) != len(boxes) else flat_all,
         list(range(len(boxes))))


def draw_ticks(png: bytes, boxes: list[list[int]], done: set[int]) -> bytes:
    im = Image.open(io.BytesIO(png)).convert("RGB")
    d = ImageDraw.Draw(im)
    for i in sorted(done):
        if not 0 <= i < len(boxes):
            continue
        x, y, w, h = boxes[i][:4]
        lw = max(5, int(w * 0.22))
        pts = [(x + w * 0.05, y + h * 0.45), (x + w * 0.28, y + h * 0.72), (x + w * 0.42, y + h * 1.02),
               (x + w * 0.75, y + h * 0.20), (x + w * 1.25, y - h * 0.45)]
        d.line(pts, fill=TICK_COLOUR, width=lw, joint="curve")
        r = lw // 2
        for px, py in (pts[0], pts[-1]):
            d.ellipse((px - r, py - r, px + r, py + r), fill=TICK_COLOUR)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()
