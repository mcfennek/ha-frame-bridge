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


def find_boxes(png: bytes) -> list[list[int]]:
    """[x, y, w, h] of every empty square checkbox, in pixels of the picture."""
    cv2 = _cv2()
    img = np.array(Image.open(io.BytesIO(png)).convert("L"))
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
    return [b for card in group_cards(out) for b in card]


def group_cards(boxes: list[list[int]]) -> list[list[list[int]]]:
    """Boxes underneath each other at the same left edge form one card (one category).
    Cards in reading order: rows of cards from top to bottom, left to right."""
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
    cards.sort(key=lambda c: c[0][1])
    rows: list[list[list[list[int]]]] = []
    for c in cards:
        if rows and abs(c[0][1] - rows[-1][0][0][1]) < c[0][3] * 4:
            rows[-1].append(c)
        else:
            rows.append([c])
    return [c for row in rows for c in sorted(row, key=lambda c: c[0][0])]


def card_sizes(boxes: list[list[int]]) -> list[int]:
    return [len(c) for c in group_cards(boxes)]


def assign(categories: list[dict], boxes: list[list[int]]) -> None:
    """Writes item['box'] = index into boxes. Card by card when the numbers fit, else in plain order."""
    for c in categories:
        for it in c["items"]:
            it.pop("box", None)
    sizes = card_sizes(boxes)
    # entries already ticked in the picture have no empty box any more, so also try with the open ones only
    for pick in (lambda it: True, lambda it: not it["done"]):
        per_cat = [[it for it in c["items"] if pick(it)] for c in categories]
        flat = [it for group in per_cat for it in group]
        if [len(g) for g in per_cat if g] == sizes or len(flat) == len(boxes):
            for i, it in enumerate(flat[:len(boxes)]):
                it["box"] = i
            return
    # different numbers: match categories to cards in order, as far as each goes
    start = 0
    for c, n in zip(categories, sizes):
        for k, it in enumerate(c["items"][:n]):
            it["box"] = start + k
        start += n


def draw_ticks(png: bytes, boxes: list[list[int]], done: set[int]) -> bytes:
    im = Image.open(io.BytesIO(png)).convert("RGB")
    d = ImageDraw.Draw(im)
    for i in sorted(done):
        if not 0 <= i < len(boxes):
            continue
        x, y, w, h = boxes[i]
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
