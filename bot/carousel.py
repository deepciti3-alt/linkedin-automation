"""Premium LinkedIn carousels: designed 1080x1350 slides rendered with Pillow, packed into a PDF.

Design system: one font family (Poppins), a colour theme per post (gradient background, glow,
subtle dot grid), cards with rounded corners, accent-highlighted **key words**, generated visuals
(timelines, big numbers, comparison cards, chat bubbles), an optional stock photo on the cover,
and a progress bar on every slide.
"""
from __future__ import annotations

import io
import logging
import os
import re
from pathlib import Path

from . import paths

log = logging.getLogger("bot.carousel")

W, H = 1080, 1350
M = 84  # side margin

THEMES = {
    "midnight": {"bg": ("#0A1224", "#14264D"), "surface": "#15284F", "surface2": "#1C3363", "text": "#F4F6FB",
                 "muted": "#A8B3CB", "accent": "#FF8A3D", "accent2": "#5CC8FF", "line": "#2B4070", "dark": True},
    "aurora": {"bg": ("#160E30", "#2C1B5C"), "surface": "#271C52", "surface2": "#322667", "text": "#F7F4FF",
               "muted": "#B8ADDA", "accent": "#FFC145", "accent2": "#7CF2C8", "line": "#433677", "dark": True},
    "forest": {"bg": ("#0A2620", "#123D32"), "surface": "#15443A", "surface2": "#1B5246", "text": "#F1F8F4",
               "muted": "#A6C8BB", "accent": "#F2C14E", "accent2": "#7FE0B6", "line": "#25594C", "dark": True},
    "sunset": {"bg": ("#FFF6EF", "#FFE2CF"), "surface": "#FFFFFF", "surface2": "#FFF0E5", "text": "#23160E",
               "muted": "#7A6456", "accent": "#E0523B", "accent2": "#F09A3E", "line": "#F0D2C0", "dark": False},
    "paper": {"bg": ("#FFFFFF", "#F6F2EE"), "surface": "#FFFFFF", "surface2": "#FBF1EA", "text": "#1C1C1E",
              "muted": "#68686E", "accent": "#B5473A", "accent2": "#D9822B", "line": "#E8E1D9", "dark": False},
}
THEME_NAMES = list(THEMES)

FONT_FILES = {
    "regular": "Poppins-Regular.ttf", "medium": "Poppins-Medium.ttf", "semibold": "Poppins-SemiBold.ttf",
    "bold": "Poppins-Bold.ttf", "extrabold": "Poppins-ExtraBold.ttf",
}
FALLBACK_FONTS = {
    "regular": [r"C:\Windows\Fonts\segoeui.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
    "medium": [r"C:\Windows\Fonts\seguisb.ttf", r"C:\Windows\Fonts\segoeui.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
    "semibold": [r"C:\Windows\Fonts\seguisb.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
    "bold": [r"C:\Windows\Fonts\segoeuib.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
    "extrabold": [r"C:\Windows\Fonts\segoeuib.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
}


def available() -> bool:
    try:
        import PIL  # noqa: F401  (Pillow comes with fpdf2)
        return bool(PIL)
    except ImportError:
        return False


# ---------------------------------------------------------------- helpers

_font_cache: dict = {}


def font(weight: str, size: int):
    from PIL import ImageFont

    key = (weight, size)
    if key in _font_cache:
        return _font_cache[key]
    cands = [str(paths.FONTS / FONT_FILES[weight])] + FALLBACK_FONTS.get(weight, [])
    for c in cands:
        if os.path.exists(c):
            try:
                f = ImageFont.truetype(c, size)
                _font_cache[key] = f
                return f
            except OSError:
                continue
    f = ImageFont.load_default()
    _font_cache[key] = f
    return f


def hex2rgb(h: str, a: int | None = None):
    h = h.lstrip("#")
    rgb = tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    return rgb + (a,) if a is not None else rgb


def mix(c1: str, c2: str, t: float) -> tuple:
    a, b = hex2rgb(c1), hex2rgb(c2)
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def clean(s: str) -> str:
    s = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", s or "")
    return s.replace("\u2014", " - ").replace("→", "-").strip()


def tokens(text: str) -> list[tuple[str, bool]]:
    """'Use **one boring task** first' -> [(Use,F),(one,T),(boring,T),(task,T),(first,F)]"""
    out, hl = [], False
    for part in re.split(r"(\*\*)", clean(text)):
        if part == "**":
            hl = not hl
            continue
        for w in part.split():
            out.append((w, hl))
    return out


class Rich:
    """Word-wrapped text with accent-coloured highlighted words."""

    def __init__(self, text: str, size: int, weight: str = "medium", hl_weight: str | None = None, lh: float = 1.28):
        self.toks = tokens(text)
        self.size, self.weight, self.hlw, self.lh = size, weight, hl_weight or ("extrabold" if weight in ("bold", "extrabold") else "bold"), lh

    def lines(self, width: int) -> list[list[tuple[str, bool]]]:
        f, fh = font(self.weight, self.size), font(self.hlw, self.size)
        space = f.getlength(" ")
        lines, cur, cur_w = [], [], 0.0
        for w, hl in self.toks:
            ww = (fh if hl else f).getlength(w)
            if cur and cur_w + space + ww > width:
                lines.append(cur)
                cur, cur_w = [], 0.0
            cur.append((w, hl))
            cur_w += (space if len(cur) > 1 else 0) + ww
        if cur:
            lines.append(cur)
        return lines

    def height(self, width: int) -> int:
        return int(len(self.lines(width)) * self.size * self.lh)

    def draw(self, d, x: int, y: int, width: int, color, hl_color, align: str = "left") -> int:
        f, fh = font(self.weight, self.size), font(self.hlw, self.size)
        space = f.getlength(" ")
        for line in self.lines(width):
            lw = sum((fh if hl else f).getlength(w) for w, hl in line) + space * (len(line) - 1)
            cx = x + (width - lw) / 2 if align == "center" else (x + width - lw if align == "right" else x)
            for w, hl in line:
                d.text((cx, y), w, font=fh if hl else f, fill=hl_color if hl else color)
                cx += (fh if hl else f).getlength(w) + space
            y += int(self.size * self.lh)
        return y


def fit(text: str, width: int, max_h: int, sizes, weight="medium", lh=1.28) -> Rich:
    r = None
    for s in sizes:
        r = Rich(text, s, weight, lh=lh)
        if r.height(width) <= max_h:
            return r
    return r


# ---------------------------------------------------------------- canvas


class Slide:
    def __init__(self, theme: dict):
        from PIL import Image, ImageDraw

        self.t = theme
        self.img = Image.new("RGB", (W, H), theme["bg"][0])
        self._background()
        self.d = ImageDraw.Draw(self.img, "RGBA")

    def _background(self):
        from PIL import Image, ImageDraw, ImageFilter

        t = self.t
        # diagonal gradient
        grad = Image.new("RGB", (W, H))
        gd = ImageDraw.Draw(grad)
        for y in range(H):
            gd.line([(0, y), (W, y)], fill=mix(t["bg"][0], t["bg"][1], y / H))
        self.img.paste(grad)
        # soft glows (generated "image" feel, no clip-art)
        glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        g = ImageDraw.Draw(glow)
        a1 = 70 if t["dark"] else 55
        g.ellipse([W - 520, -260, W + 260, 520], fill=hex2rgb(t["accent"], a1))
        g.ellipse([-320, H - 520, 420, H + 220], fill=hex2rgb(t["accent2"], a1 - 15))
        glow = glow.filter(ImageFilter.GaussianBlur(140))
        self.img.paste(glow, (0, 0), glow)
        # subtle dot grid
        dots = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dd = ImageDraw.Draw(dots)
        dot = hex2rgb("#FFFFFF" if t["dark"] else "#000000", 16)
        for yy in range(40, H, 44):
            for xx in range(40, W, 44):
                dd.ellipse([xx, yy, xx + 3, yy + 3], fill=dot)
        self.img.paste(dots, (0, 0), dots)

    # -- primitives
    def card(self, box, fill=None, radius=30, outline=None, width=2, alpha=255):
        fill = fill or self.t["surface"]
        self.d.rounded_rectangle(box, radius=radius, fill=hex2rgb(fill, alpha) if isinstance(fill, str) else fill,
                                 outline=hex2rgb(outline) if outline else None, width=width if outline else 0)

    def pill(self, x, y, text, fg=None, bg=None, size=28):
        f = font("semibold", size)
        tw = f.getlength(text)
        h = int(size * 1.9)
        self.d.rounded_rectangle([x, y, x + tw + size * 1.6, y + h], radius=h // 2, fill=hex2rgb(bg or self.t["accent"]))
        self.d.text((x + size * 0.8, y + (h - size * 1.25) / 2), text, font=f, fill=hex2rgb(fg or self._on_accent()))
        return x + tw + size * 1.6

    def _on_accent(self):
        r, g, b = hex2rgb(self.t["accent"])
        return "#1A1A1A" if (r * 0.299 + g * 0.587 + b * 0.114) > 150 else "#FFFFFF"

    def check(self, x, y, s, color):
        self.d.line([(x, y + s * 0.55), (x + s * 0.38, y + s * 0.9), (x + s, y + s * 0.1)], fill=hex2rgb(color), width=max(4, s // 6), joint="curve")

    def cross(self, x, y, s, color):
        w = max(4, s // 6)
        self.d.line([(x, y), (x + s, y + s)], fill=hex2rgb(color), width=w)
        self.d.line([(x + s, y), (x, y + s)], fill=hex2rgb(color), width=w)

    def arrow(self, x, y, s, color):
        w = max(4, s // 7)
        self.d.line([(x, y + s / 2), (x + s, y + s / 2)], fill=hex2rgb(color), width=w)
        self.d.line([(x + s * 0.6, y + s * 0.15), (x + s, y + s / 2), (x + s * 0.6, y + s * 0.85)], fill=hex2rgb(color), width=w, joint="curve")

    def footer(self, i: int, n: int, author: str, handle: str):
        t = self.t
        y = H - 112
        # progress bar
        seg_w = (W - 2 * M - (n - 1) * 8) / max(n, 1)
        for k in range(n):
            x0 = M + k * (seg_w + 8)
            col = hex2rgb(t["accent"]) if k < i else hex2rgb(t["line"])
            self.d.rounded_rectangle([x0, y, x0 + seg_w, y + 8], radius=4, fill=col)
        # author
        if author:
            initials = "".join(p[0] for p in author.split()[:2]).upper()
            self.d.ellipse([M, y + 30, M + 52, y + 82], fill=hex2rgb(t["accent"]))
            fi = font("bold", 22)
            self.d.text((M + 26 - fi.getlength(initials) / 2, y + 42), initials, font=fi, fill=hex2rgb(self._on_accent()))
            self.d.text((M + 68, y + 30), clean(author), font=font("semibold", 26), fill=hex2rgb(t["text"]))
            if handle:
                self.d.text((M + 68, y + 60), clean(handle), font=font("regular", 22), fill=hex2rgb(t["muted"]))
        num = f"{i:02d} / {n:02d}"
        fn = font("semibold", 24)
        self.d.text((W - M - fn.getlength(num), y + 44), num, font=fn, fill=hex2rgb(t["muted"]))

    def header(self, i: int, label: str):
        t = self.t
        self.d.text((M, 86), f"{i:02d}", font=font("extrabold", 40), fill=hex2rgb(t["accent"]))
        self.d.line([(M + 74, 112), (M + 150, 112)], fill=hex2rgb(t["line"]), width=3)
        if label:
            self.d.text((M + 168, 92), clean(label), font=font("medium", 26), fill=hex2rgb(t["muted"]))

    def heading(self, text: str, y: int = 168, max_h: int = 260, sizes=(76, 70, 64, 58, 52)) -> int:
        r = fit(text, W - 2 * M, max_h, sizes, weight="extrabold", lh=1.12)
        return r.draw(self.d, M, y, W - 2 * M, hex2rgb(self.t["text"]), hex2rgb(self.t["accent"])) + 34


# ---------------------------------------------------------------- layouts

BOTTOM = H - 150  # content must end above the footer


def _items(s: dict, key: str = "items") -> list[str]:
    items = [clean(x) for x in (s.get(key) or []) if str(x).strip()]
    if not items and key == "items":
        items = [clean(x).lstrip("-•0123456789. ") for x in re.split(r"\n+", s.get("body") or "") if x.strip()]
    return items[:6]


def _spread(avail: int, total: int, n_gaps: int, max_gap: int = 40) -> tuple[int, int]:
    """Returns (top offset, extra gap) so a block fills the slide instead of hugging the top."""
    spare = max(0, avail - total)
    extra = min(spare // (n_gaps + 2), max_gap) if n_gaps else 0
    left = spare - extra * n_gaps
    return int(left * 0.42), extra


def lay_points(sl: Slide, s: dict, y: int, numbered: bool = True):
    t = sl.t
    items = _items(s) or [clean(s.get("body", ""))]
    gap = 22
    avail = BOTTOM - y
    for size in (50, 46, 42, 39, 36, 33, 30, 28):
        rows = [Rich(it, size, "medium") for it in items]
        hs = [max(r.height(W - 2 * M - 150), int(size * 1.28)) + 64 for r in rows]
        if sum(hs) + gap * (len(hs) - 1) <= avail * 0.92:
            break
    total = sum(hs) + gap * (len(hs) - 1)
    off, extra = _spread(avail, total, len(hs) - 1, 34)
    y += off
    for k, (r, h) in enumerate(zip(rows, hs), start=1):
        sl.card([M, y, W - M, y + h], radius=28, alpha=235)
        cx, cy = M + 60, y + h // 2
        if numbered:
            sl.d.ellipse([cx - 32, cy - 32, cx + 32, cy + 32], fill=hex2rgb(t["accent"]))
            fn = font("bold", 32)
            sl.d.text((cx - fn.getlength(str(k)) / 2, cy - 24), str(k), font=fn, fill=hex2rgb(sl._on_accent()))
        else:
            sl.check(cx - 20, cy - 18, 40, t["accent"])
        r.draw(sl.d, M + 120, y + 32, W - 2 * M - 150, hex2rgb(t["text"]), hex2rgb(t["accent"]))
        y += h + gap + extra


def lay_steps(sl: Slide, s: dict, y: int):
    t = sl.t
    items = _items(s)
    avail = BOTTOM - y
    for size in (50, 46, 42, 39, 36, 33, 30, 28):
        rows = [Rich(it, size, "medium") for it in items]
        hs = [max(r.height(W - 2 * M - 140), 70) + 50 for r in rows]
        if sum(hs) <= avail * 0.92:
            break
    off, extra = _spread(avail, sum(hs), len(hs) - 1, 50)
    y += off
    x = M + 38
    ys = []
    yy = y
    for h in hs:
        ys.append(yy)
        yy += h + extra
    sl.d.line([(x, ys[0] + 36), (x, ys[-1] + 36)], fill=hex2rgb(t["line"]), width=6)
    for k, (r, h, y0) in enumerate(zip(rows, hs, ys), start=1):
        sl.d.ellipse([x - 38, y0, x + 38, y0 + 76], fill=hex2rgb(t["accent"]))
        fn = font("extrabold", 36)
        sl.d.text((x - fn.getlength(str(k)) / 2, y0 + 12), str(k), font=fn, fill=hex2rgb(sl._on_accent()))
        r.draw(sl.d, M + 128, y0 + 8, W - 2 * M - 140, hex2rgb(t["text"]), hex2rgb(t["accent"]))


def lay_big_number(sl: Slide, s: dict, y: int):
    t = sl.t
    stat = clean(s.get("stat") or "")
    label = s.get("stat_label") or ""
    body = s.get("body") or ""
    avail = BOTTOM - y
    for size in (340, 300, 260, 220, 180, 150):
        f = font("extrabold", size)
        if f.getlength(stat) <= W - 2 * M:
            break
    lab = Rich(label, 56, "bold") if label else None
    bod = Rich(body, 40, "regular", lh=1.4) if body else None
    block_h = int(size * 1.0) + (lab.height(W - 2 * M) + 28 if lab else 0) + (bod.height(W - 2 * M) if bod else 0)
    y += max(0, int((avail - block_h) * 0.42))
    sl.d.text((M - 6, y - int(size * 0.2)), stat, font=f, fill=hex2rgb(t["accent"]))
    y += int(size * 1.0)
    if lab:
        y = lab.draw(sl.d, M, y, W - 2 * M, hex2rgb(t["text"]), hex2rgb(t["accent"])) + 28
    if bod:
        bod.draw(sl.d, M, y, W - 2 * M, hex2rgb(t["muted"]), hex2rgb(t["accent"]))


def lay_compare(sl: Slide, s: dict, y: int):
    t = sl.t
    left, right = _items(s, "left_items"), _items(s, "right_items")
    lt, rt = clean(s.get("left_title") or "Before"), clean(s.get("right_title") or "After")
    gap = 28
    cw = (W - 2 * M - gap) // 2
    avail = BOTTOM - y
    for size in (40, 37, 34, 31, 28, 26, 24):
        def col_h(items):
            return 130 + sum(Rich(i, size, "medium").height(cw - 104) + 30 for i in items)
        need = max(col_h(left), col_h(right))
        if need <= avail * 0.9:
            break
    tsize = min(42, size + 6)
    for tl in (lt, rt):
        while font("extrabold", tsize).getlength(tl) > cw - 60 and tsize > 26:
            tsize -= 2
    h = min(int(need + 40), avail)
    y += int((avail - h) * 0.42)
    for k, (title, items, good) in enumerate(((lt, left, False), (rt, right, True))):
        x0 = M + k * (cw + gap)
        if good:
            sl.card([x0, y, x0 + cw, y + h], fill=t["surface2"], radius=30, outline=t["accent"], width=4)
        else:
            sl.card([x0, y, x0 + cw, y + h], fill=t["surface"], radius=30, alpha=210)
        sl.d.text((x0 + 36, y + 34), title, font=font("extrabold", tsize), fill=hex2rgb(t["accent"] if good else t["muted"]))
        yy = y + 130
        for it in items:
            if good:
                sl.check(x0 + 36, yy + 8, 32, t["accent"])
            else:
                sl.cross(x0 + 40, yy + 12, 24, t["muted"])
            yy = Rich(it, size, "medium").draw(sl.d, x0 + 90, yy, cw - 104, hex2rgb(t["text"]), hex2rgb(t["accent"])) + 30


def lay_chat(sl: Slide, s: dict, y: int):
    t = sl.t
    msgs = [m for m in (s.get("chat") or []) if str(m.get("text", "")).strip()][:6]
    if not msgs:
        return lay_text(sl, s, y)
    who_first = clean(msgs[0].get("who", ""))
    avail = BOTTOM - y
    maxw = int((W - 2 * M) * 0.8)
    for size in (46, 42, 39, 36, 33, 30, 28):
        bubbles = [(clean(m.get("who", "")), Rich(m.get("text", ""), size, "medium")) for m in msgs]
        total = sum(b.height(maxw - 70) + 44 + 38 + 26 for _, b in bubbles)
        if total <= avail * 0.92:
            break
    off, extra = _spread(avail, total, len(bubbles) - 1, 30)
    y += off
    for who, r in bubbles:
        right = who != who_first
        lines = r.lines(maxw - 70)
        f, fh = font("medium", r.size), font("bold", r.size)
        lw = max(sum((fh if hl else f).getlength(w) for w, hl in ln) + f.getlength(" ") * (len(ln) - 1) for ln in lines)
        bw, bh = int(lw) + 70, r.height(maxw - 70) + 44
        x0 = W - M - bw if right else M
        fw = font("semibold", 26)
        sl.d.text((x0 + (bw - fw.getlength(who) if right else 4), y), who, font=fw, fill=hex2rgb(t["muted"]))
        y += 38
        if right:
            sl.card([x0, y, x0 + bw, y + bh], fill=t["accent"], radius=32)
            r.draw(sl.d, x0 + 35, y + 20, bw - 70, hex2rgb(sl._on_accent()), hex2rgb(sl._on_accent()))
        else:
            sl.card([x0, y, x0 + bw, y + bh], fill=t["surface2"], radius=32)
            r.draw(sl.d, x0 + 35, y + 20, bw - 70, hex2rgb(t["text"]), hex2rgb(t["accent"]))
        y += bh + 26 + extra


def lay_quote(sl: Slide, s: dict, y: int):
    t = sl.t
    has_who = bool(s.get("body"))
    q = fit(s.get("body") or s.get("heading") or "", W - 2 * M, BOTTOM - y - 300, (78, 70, 64, 58, 52, 46, 40), weight="semibold", lh=1.28)
    qh = q.height(W - 2 * M)
    block = 200 + qh + (90 if has_who else 0)
    top = y + max(0, int((BOTTOM - y - block) * 0.45))
    sl.d.text((M - 12, top - 40), "\u201c", font=font("extrabold", 340), fill=hex2rgb(t["accent"], 120))
    yy = q.draw(sl.d, M, top + 200, W - 2 * M, hex2rgb(t["text"]), hex2rgb(t["accent"])) + 44
    who = clean(s.get("heading") if has_who else "")
    if who:
        sl.d.line([(M, yy + 24), (M + 64, yy + 24)], fill=hex2rgb(t["accent"]), width=6)
        sl.d.text((M + 86, yy), who, font=font("semibold", 38), fill=hex2rgb(t["muted"]))


def lay_text(sl: Slide, s: dict, y: int):
    t = sl.t
    body = s.get("body") or " ".join(s.get("items") or [])
    r = fit(body, W - 2 * M - 90, BOTTOM - y - 100, (56, 52, 48, 44, 40, 36, 32), weight="medium", lh=1.38)
    h = r.height(W - 2 * M - 90) + 100
    y += max(0, int((BOTTOM - y - h) * 0.42))
    sl.card([M, y, W - M, y + h], radius=32, alpha=235)
    sl.d.rounded_rectangle([M, y, M + 12, y + h], radius=6, fill=hex2rgb(t["accent"]))
    r.draw(sl.d, M + 56, y + 50, W - 2 * M - 90, hex2rgb(t["text"]), hex2rgb(t["accent"]))


def lay_cta(sl: Slide, s: dict, y: int, author: str):
    t = sl.t
    q = s.get("body") or ""
    r = fit(q, W - 2 * M - 110, 380, (54, 50, 46, 42, 38), weight="semibold", lh=1.28) if q else None
    qh = (r.height(W - 2 * M - 110) + 110) if r else 0
    block = qh + 80 + 70 + 60 + 60
    y += max(0, int((BOTTOM - y - block) * 0.42))
    if r:
        sl.card([M, y, W - M, y + qh], fill=t["accent"], radius=36)
        r.draw(sl.d, M + 55, y + 55, W - 2 * M - 110, hex2rgb(sl._on_accent()), hex2rgb(sl._on_accent()))
        y += qh + 80
    sl.d.text((M, y), "Found this useful?", font=font("bold", 46), fill=hex2rgb(t["text"]))
    y += 74
    line = f"Follow {author} for more" if author else "Follow for more like this"
    sl.d.text((M, y), line, font=font("medium", 38), fill=hex2rgb(t["muted"]))
    y += 60
    sl.d.text((M, y), "Repost to help one friend", font=font("medium", 38), fill=hex2rgb(t["muted"]))


LAYOUTS = {"points": lay_points, "steps": lay_steps, "big_number": lay_big_number, "compare": lay_compare,
           "chat": lay_chat, "quote": lay_quote, "text": lay_text}


# ---------------------------------------------------------------- cover + photo


def fetch_photo(query: str, out: Path):
    """Optional cover photo from Pexels (free licence). Needs PEXELS_API_KEY in .env."""
    key = os.environ.get("PEXELS_API_KEY", "").strip()
    if not key or not query:
        return None
    try:
        import requests
        from PIL import Image

        r = requests.get("https://api.pexels.com/v1/search", params={"query": query, "per_page": 5, "orientation": "landscape"},
                         headers={"Authorization": key}, timeout=15)
        photos = r.json().get("photos") or []
        if not photos:
            return None
        url = photos[0]["src"].get("large2x") or photos[0]["src"].get("large")
        img = Image.open(io.BytesIO(requests.get(url, timeout=30).content)).convert("RGB")
        out.parent.mkdir(parents=True, exist_ok=True)
        img.save(out, "JPEG", quality=90)
        return img
    except Exception as e:  # noqa: BLE001 - photos are optional
        log.info("No cover photo (%s)", e)
        return None


def cover(theme: dict, c: dict, n: int, author: str, handle: str, label: str, photo=None) -> Slide:
    from PIL import Image, ImageDraw, ImageOps

    sl = Slide(theme)
    t = theme
    top = 96
    if photo is not None:
        ph_h = 560
        ph = ImageOps.fit(photo, (W - 2 * M, ph_h), method=Image.LANCZOS)
        mask = Image.new("L", ph.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, ph.size[0], ph.size[1]], radius=36, fill=255)
        # tint the photo slightly towards the theme so it belongs to the design
        tint = Image.new("RGB", ph.size, hex2rgb(t["bg"][1]))
        ph = Image.blend(ph, tint, 0.18)
        sl.img.paste(ph, (M, top), mask)
        sl.d = ImageDraw.Draw(sl.img, "RGBA")
        top += ph_h + 50
    else:
        # generated visual: rings + orb
        cx, cy = W - 250, 330
        for k, rad in enumerate((230, 170, 110)):
            sl.d.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], outline=hex2rgb(t["accent"] if k == 2 else t["line"]), width=4 if k else 3)
        sl.d.ellipse([cx - 58, cy - 58, cx + 58, cy + 58], fill=hex2rgb(t["accent"]))
        sl.d.ellipse([cx + 120, cy - 190, cx + 150, cy - 160], fill=hex2rgb(t["accent2"]))
        top = 640
        if label:
            sl.pill(M, 110, clean(label))
    if photo is not None and label:
        sl.pill(M, top - 20, clean(label))
        top += 70
    title = c.get("title") or ""
    sub = c.get("subtitle") or ""
    space = BOTTOM - top - 70 - (110 if sub else 0)
    r = fit(title, W - 2 * M, space, (104, 96, 88, 80, 72, 64), weight="extrabold", lh=1.08)
    y = r.draw(sl.d, M, top, W - 2 * M, hex2rgb(t["text"]), hex2rgb(t["accent"])) + 26
    if sub:
        y = Rich(sub, 36, "medium").draw(sl.d, M, y, W - 2 * M, hex2rgb(t["muted"]), hex2rgb(t["accent"])) + 10
    # swipe cue
    fy = H - 196
    fs = font("semibold", 28)
    txt = "Swipe"
    sl.d.text((W - M - 70 - fs.getlength(txt), fy), txt, font=fs, fill=hex2rgb(t["text"]))
    sl.arrow(W - M - 52, fy + 2, 46, t["accent"])
    sl.footer(1, n, author, handle)
    return sl


# ---------------------------------------------------------------- public API


def pick_theme(cfg: dict, pillar: str = "", genre: str = "") -> dict:
    name = str((cfg.get("carousel") or {}).get("theme") or "auto")
    if name not in THEMES:
        by_pillar = {"funny": "sunset", "story": "paper", "motivational": "aurora"}
        by_genre = {"ai_automation": "aurora", "ai_at_work": "forest", "tech_terms": "forest", "websites": "sunset",
                    "new_apps": "midnight"}
        name = by_pillar.get(pillar) or by_genre.get(genre) or "midnight"
    return THEMES[name]


def render(carousel: dict, out_dir: Path, cfg: dict, pillar: str = "", genre: str = "", label: str = "") -> dict:
    """Renders slides to out_dir/slide-XX.jpg + out_dir.pdf. Returns {"pdf": path, "previews": [paths]}."""
    theme = pick_theme(cfg, pillar, genre)
    prof = cfg.get("profile") or {}
    author, handle = prof.get("name", ""), prof.get("handle", "")
    slides = [s for s in (carousel.get("slides") or []) if s.get("heading") or s.get("body") or s.get("items")][:9]
    n = len(slides) + 1
    photo = None
    if (cfg.get("carousel") or {}).get("photos", True) and carousel.get("image_query"):
        photo = fetch_photo(carousel["image_query"], out_dir / "cover-photo.jpg")
    pages = [cover(theme, carousel, n, author, handle, label, photo)]
    for i, s in enumerate(slides, start=2):
        sl = Slide(theme)
        sl.header(i, label)
        layout = s.get("layout") or "points"
        if layout == "cta":
            y = sl.heading(s.get("heading", ""), y=190, sizes=(84, 76, 68, 60))
            lay_cta(sl, s, y, author)
        elif layout == "quote":
            lay_quote(sl, s, 190)
        else:
            y = sl.heading(s.get("heading", ""))
            LAYOUTS.get(layout, lay_points)(sl, s, y)
        sl.footer(i, n, author, handle)
        pages.append(sl)
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("slide-*.jpg"):
        old.unlink()
    previews = []
    for k, sl in enumerate(pages, start=1):
        p = out_dir / f"slide-{k:02d}.jpg"
        sl.img.resize((540, 675)).save(p, "JPEG", quality=85)
        previews.append(p)
    pdf = out_dir.with_suffix(".pdf")
    imgs = [sl.img for sl in pages]
    imgs[0].save(pdf, "PDF", save_all=True, append_images=imgs[1:], resolution=150, quality=92)
    return {"pdf": pdf, "previews": previews}


def plain_title(text: str) -> str:
    """'ChatGPT can now **pay**' -> 'ChatGPT can now pay' (LinkedIn shows document titles as plain text)."""
    return re.sub(r"\s+", " ", clean(text).replace("**", "")).strip()


# ---------------------------------------------------------------- single image posts


def lay_headline(sl: Slide, s: dict, y: int):
    """One big statement, centred in the free space. Optional smaller line under it."""
    t = sl.t
    text = s.get("body") or " ".join(s.get("items") or [])
    sub = s.get("stat_label") or ""
    big = fit(text, W - 2 * M, BOTTOM - y - 220, (96, 88, 80, 72, 64, 58, 52), weight="extrabold", lh=1.12)
    sm = Rich(sub, 40, "medium", lh=1.35) if sub else None
    h = big.height(W - 2 * M) + ((sm.height(W - 2 * M) + 50) if sm else 0)
    y += max(0, int((BOTTOM - y - h) * 0.45))
    y = big.draw(sl.d, M, y, W - 2 * M, hex2rgb(t["text"]), hex2rgb(t["accent"])) + 50
    if sm:
        sl.d.rounded_rectangle([M, y - 22, M + 90, y - 14], radius=4, fill=hex2rgb(t["accent"]))
        sm.draw(sl.d, M, y, W - 2 * M, hex2rgb(t["muted"]), hex2rgb(t["accent"]))


IMAGE_LAYOUTS = {**LAYOUTS, "headline": lay_headline}


def _single_footer(sl: Slide, author: str, handle: str):
    t = sl.t
    y = H - 120
    sl.d.line([(M, y), (W - M, y)], fill=hex2rgb(t["line"]), width=2)
    if author:
        initials = "".join(p[0] for p in author.split()[:2]).upper()
        sl.d.ellipse([M, y + 30, M + 56, y + 86], fill=hex2rgb(t["accent"]))
        fi = font("bold", 24)
        sl.d.text((M + 28 - fi.getlength(initials) / 2, y + 43), initials, font=fi, fill=hex2rgb(sl._on_accent()))
        sl.d.text((M + 74, y + 30), clean(author), font=font("semibold", 28), fill=hex2rgb(t["text"]))
        if handle:
            sl.d.text((M + 74, y + 62), clean(handle), font=font("regular", 22), fill=hex2rgb(t["muted"]))


def render_image(spec: dict, out_path: Path, cfg: dict, pillar: str = "", genre: str = "") -> Path:
    """One designed 1080x1350 image for a normal post (quote card, joke chat, expectation vs reality, big stat...)."""
    theme = pick_theme(cfg, pillar, genre)
    prof = cfg.get("profile") or {}
    author, handle = prof.get("name", ""), prof.get("handle", "")
    sl = Slide(theme)
    kicker = clean(spec.get("kicker") or "")
    top = 96
    if kicker:
        sl.pill(M, top, kicker[:40], size=30)
        top += 100
    layout = spec.get("layout") or "headline"
    if layout == "quote":
        lay_quote(sl, spec, top)
    elif layout == "headline":
        y = sl.heading(spec.get("heading", ""), y=top + 10, max_h=300) if spec.get("heading") else top
        lay_headline(sl, spec, y)
    else:
        y = sl.heading(spec.get("heading", ""), y=top + 10, max_h=300, sizes=(80, 72, 66, 60, 54))
        IMAGE_LAYOUTS.get(layout, lay_points)(sl, spec, y)
    _single_footer(sl, author, handle)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sl.img.save(out_path, "PNG", optimize=True)
    return out_path


def render_image_for_draft(draft_id: str, spec: dict, cfg: dict, pillar: str = "", genre: str = "") -> str | None:
    if not spec or not available():
        return None
    try:
        out = render_image(spec, paths.CAROUSELS / f"{draft_id}-image.png", cfg, pillar, genre)
        return str(out.relative_to(paths.ROOT)).replace("\\", "/")
    except Exception as e:  # noqa: BLE001
        log.warning("Image render failed for %s: %s", draft_id, e, exc_info=True)
        return None


def render_for_draft(draft_id: str, carousel: dict, cfg: dict, pillar: str = "", genre: str = "", label: str = "") -> dict | None:
    if not carousel or not available():
        return None
    try:
        res = render(carousel, paths.CAROUSELS / draft_id, cfg, pillar, genre, label)
        rel = lambda p: str(Path(p).relative_to(paths.ROOT)).replace("\\", "/")  # noqa: E731
        return {"pdf": rel(res["pdf"]), "previews": [rel(p) for p in res["previews"]]}
    except Exception as e:  # noqa: BLE001
        log.warning("Carousel render failed for %s: %s", draft_id, e, exc_info=True)
        return None

