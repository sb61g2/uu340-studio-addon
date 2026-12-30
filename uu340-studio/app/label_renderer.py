#!/usr/bin/env python3
"""Pixel-accurate 2.2" BWR (212x104) e-paper label renderer for UU340 Studio.

Renders crisp 1-bit Black / White / Red labels (no gray anti-aliasing) with:
- 6 shop/toolbox layout styles (Toolbox Pro, High-Vis Red, Industrial Dark, Split Drawer, Big Bold, Hazard)
- Custom header/accent colors, borders, font scale, 1/2-column item lists, badges, 180° flip
- Crisp hand-drawn 1-bit geometric icons (wrench, bolt, electric, battery, measure, scissors, box, hazard, gear, none)
"""
from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

W, H = 212, 104
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
RED = (220, 0, 0)

FONT_BOLD_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/DIN Alternate Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/Library/Fonts/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/ttf-dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)
FONT_REG_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/Library/Fonts/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/ttf-dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)
FONT_MONO_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Courier New Bold.ttf",
    "/System/Library/Fonts/Menlo.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/ttf-dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
)

_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


def _font(size: int, bold: bool = True, mono: bool = False):
    kind = "mono" if mono else ("bold" if bold else "reg")
    key = (kind, max(8, int(size)))
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    cands = FONT_MONO_CANDIDATES if mono else (FONT_BOLD_CANDIDATES if bold else FONT_REG_CANDIDATES)
    for fp in cands:
        if Path(fp).exists():
            try:
                f = ImageFont.truetype(fp, key[1])
                _FONT_CACHE[key] = f
                return f
            except Exception:
                pass
    f = ImageFont.load_default()
    _FONT_CACHE[key] = f
    return f


def _text_w(draw: ImageDraw.ImageDraw, text: str, font) -> int:
    if not text:
        return 0
    box = draw.textbbox((0, 0), text, font=font)
    return int(box[2] - box[0])


def _text_h(draw: ImageDraw.ImageDraw, text: str, font) -> int:
    box = draw.textbbox((0, 0), text or "Ag", font=font)
    return int(box[3] - box[1])


def _fit_text(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> str:
    text = (text or "").strip()
    if not text or max_w <= 6:
        return ""
    if _text_w(draw, text, font) <= max_w:
        return text
    ell = "…"
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _text_w(draw, text[:mid].rstrip() + ell, font) <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return (text[:lo].rstrip() + ell) if lo > 0 else ""


def _best_font(draw: ImageDraw.ImageDraw, text: str, max_w: int, max_sz: int, min_sz: int = 10, bold: bool = True):
    for sz in range(max_sz, min_sz - 1, -1):
        f = _font(sz, bold=bold)
        if _text_w(draw, text, f) <= max_w:
            return f
    return _font(min_sz, bold=bold)


def _color(name: str, default=RED) -> tuple[int, int, int]:
    v = (name or "").lower()
    if v == "red":
        return RED
    if v == "black":
        return BLACK
    if v == "white":
        return WHITE
    return default


def _draw_icon(dr: ImageDraw.ImageDraw, icon: str, x: int, y: int, sz: int, fg: tuple[int, int, int], bg: tuple[int, int, int]) -> None:
    """Draw crisp 1-bit geometric shop icons inside [x, y, x+sz, y+sz]."""
    icon = (icon or "none").lower()
    if icon in ("", "none"):
        return
    cx = x + sz // 2
    cy = y + sz // 2
    r = max(4, sz // 2 - 1)
    if icon == "wrench":
        dr.line([x + 3, y + sz - 3, x + sz - 4, y + 4], fill=fg, width=3)
        dr.ellipse([x + sz - 9, y + 1, x + sz - 1, y + 9], fill=fg)
        dr.rectangle([x + sz - 5, y + 1, x + sz, y + 5], fill=bg)
        dr.ellipse([x + 1, y + sz - 7, x + 7, y + sz - 1], fill=fg)
    elif icon == "bolt":
        # Hex nut / bolt
        pts = [(cx, y + 1), (x + sz - 2, y + sz // 3), (x + sz - 2, y + 2 * sz // 3),
               (cx, y + sz - 1), (x + 2, y + 2 * sz // 3), (x + 2, y + sz // 3)]
        dr.polygon(pts, fill=fg)
        dr.ellipse([cx - 3, cy - 3, cx + 3, cy + 3], fill=bg)
    elif icon == "electric":
        pts = [(cx + 2, y + 1), (x + 3, cy + 1), (cx, cy + 1), (cx - 2, y + sz - 1), (x + sz - 3, cy - 1), (cx, cy - 1)]
        dr.polygon(pts, fill=fg)
    elif icon == "battery":
        dr.rectangle([x + 2, y + 4, x + sz - 4, y + sz - 4], outline=fg, width=2)
        dr.rectangle([x + sz - 4, cy - 2, x + sz - 1, cy + 2], fill=fg)
        dr.rectangle([x + 5, y + 7, x + 8, y + sz - 7], fill=fg)
        dr.rectangle([x + 10, y + 7, x + 12, y + sz - 7], fill=fg)
    elif icon == "measure":
        dr.rectangle([x + 1, y + 4, x + sz - 1, y + sz - 4], outline=fg, width=2)
        for tx in range(x + 4, x + sz - 3, 3):
            dr.line([tx, y + 4, tx, y + 8], fill=fg, width=1)
    elif icon == "box":
        dr.rectangle([x + 2, y + 5, x + sz - 2, y + sz - 2], outline=fg, width=2)
        dr.line([x + 2, y + 5, x + 5, y + 2, x + sz - 5, y + 2, x + sz - 2, y + 5], fill=fg, width=2)
        dr.line([cx - 2, y + 9, cx + 2, y + 9], fill=fg, width=2)
    elif icon == "hazard":
        pts = [(cx, y + 1), (x + sz - 1, y + sz - 2), (x + 1, y + sz - 2)]
        dr.polygon(pts, fill=fg)
        dr.line([cx, y + 5, cx, y + sz - 7], fill=bg, width=2)
        dr.rectangle([cx - 1, y + sz - 5, cx + 1, y + sz - 3], fill=bg)
    elif icon == "gear":
        dr.ellipse([cx - r + 2, cy - r + 2, cx + r - 2, cy + r - 2], fill=fg)
        for dx, dy in ((0, -r), (0, r), (-r, 0), (r, 0), (-r + 2, -r + 2), (r - 2, r - 2), (-r + 2, r - 2), (r - 2, -r + 2)):
            dr.rectangle([cx + dx - 1, cy + dy - 1, cx + dx + 1, cy + dy + 1], fill=fg)
        dr.ellipse([cx - 3, cy - 3, cx + 3, cy + 3], fill=bg)
    elif icon == "cut":
        dr.ellipse([x + 2, y + sz - 7, x + 7, y + sz - 2], outline=fg, width=2)
        dr.ellipse([x + 2, y + 2, x + 7, y + 7], outline=fg, width=2)
        dr.line([x + 6, y + 5, x + sz - 2, y + sz - 3], fill=fg, width=2)
        dr.line([x + 6, y + sz - 5, x + sz - 2, y + 3], fill=fg, width=2)
    elif icon == "star":
        dr.polygon([
            (cx, y + 1), (cx + 2, cy - 2), (x + sz - 1, cy - 2),
            (cx + 3, cy + 2), (x + sz - 3, y + sz - 1), (cx, cy + 4),
            (x + 3, y + sz - 1), (cx - 3, cy + 2), (x + 1, cy - 2), (cx - 2, cy - 2),
        ], fill=fg)


def _parse_items(raw: Any) -> list[str]:
    if isinstance(raw, list):
        out = [str(x).strip() for x in raw if str(x).strip()]
    else:
        txt = str(raw or "").replace("\r", "\n")
        parts: list[str] = []
        for line in txt.split("\n"):
            if "," in line and ";" not in line:
                parts.extend(p.strip() for p in line.split(","))
            elif ";" in line:
                parts.extend(p.strip() for p in line.split(";"))
            else:
                parts.append(line.strip())
        out = [p for p in parts if p]
    return out


DEFAULT_CUSTOM_ROWS: list[dict[str, Any]] = [
    {"kind": "split", "text": "{title}", "right": "{code}", "size": 16, "weight": "bold", "align": "left", "fg": "white", "bg": "red", "pad": 5, "rule": False},
    {"kind": "text", "text": "{items}", "right": "", "size": 12, "weight": "regular", "align": "left", "fg": "black", "bg": "white", "pad": 5, "rule": True},
    {"kind": "split", "text": "{cabinet}", "right": "{tag}", "size": 10, "weight": "mono", "align": "left", "fg": "red", "bg": "white", "pad": 3, "rule": False},
]


def sanitize_custom_rows(rows: Any) -> list[dict[str, Any]]:
    if not isinstance(rows, list) or not rows:
        return [dict(r) for r in DEFAULT_CUSTOM_ROWS]
    out: list[dict[str, Any]] = []
    for raw in rows[:12]:
        if not isinstance(raw, dict):
            continue
        kind = str(raw.get("kind") or "text").lower()
        if kind not in ("text", "split", "divider"):
            kind = "text"
        try:
            sz = int(raw.get("size", 14))
        except Exception:
            sz = 14
        sz = 0 if sz <= 0 else max(9, min(48, sz))
        try:
            pad = max(0, min(20, int(raw.get("pad", 4))))
        except Exception:
            pad = 4
        weight = str(raw.get("weight") or "bold").lower()
        if weight not in ("bold", "regular", "mono"):
            weight = "bold"
        align = str(raw.get("align") or "center").lower()
        if align not in ("left", "center", "right"):
            align = "center"
        fg = str(raw.get("fg") or "black").lower()
        if fg not in ("black", "white", "red"):
            fg = "black"
        bg = str(raw.get("bg") or "white").lower()
        if bg not in ("black", "white", "red"):
            bg = "white"
        out.append({
            "kind": kind,
            "text": str(raw.get("text") or "")[:160],
            "right": str(raw.get("right") or "")[:64],
            "size": sz,
            "weight": weight,
            "align": align,
            "fg": fg,
            "bg": bg,
            "pad": pad,
            "rule": bool(raw.get("rule", False)),
        })
    return out or [dict(r) for r in DEFAULT_CUSTOM_ROWS]


STYLE_PRESETS: dict[str, dict[str, Any]] = {
    "toolbox_pro": {
        "name": "Toolbox Pro",
        "layout": "banner",
        "header_color": "red",
        "accent_color": "red",
        "border": "thick",
        "font_scale": "normal",
        "columns": "auto",
        "show_code": True,
        "show_cabinet": True,
        "show_tag_id": False,
        "uppercase_title": True,
        "flip_180": False,
        "icon": "wrench",
    },
    "split_drawer": {
        "name": "Split Drawer",
        "layout": "split",
        "header_color": "red",
        "accent_color": "black",
        "border": "thick",
        "font_scale": "normal",
        "columns": "1",
        "show_code": True,
        "show_cabinet": True,
        "show_tag_id": False,
        "uppercase_title": True,
        "flip_180": False,
        "icon": "none",
    },
    "industrial_dark": {
        "name": "Industrial Dark",
        "layout": "banner",
        "header_color": "black",
        "accent_color": "red",
        "border": "thick",
        "font_scale": "normal",
        "columns": "auto",
        "show_code": True,
        "show_cabinet": True,
        "show_tag_id": False,
        "uppercase_title": True,
        "flip_180": False,
        "icon": "gear",
    },
    "big_bold": {
        "name": "Big Bold Title",
        "layout": "bold",
        "header_color": "red",
        "accent_color": "red",
        "border": "thick",
        "font_scale": "large",
        "columns": "1",
        "show_code": True,
        "show_cabinet": True,
        "show_tag_id": False,
        "uppercase_title": True,
        "flip_180": False,
        "icon": "none",
    },
    "compact_list": {
        "name": "Compact Inventory",
        "layout": "compact",
        "header_color": "black",
        "accent_color": "red",
        "border": "thin",
        "font_scale": "compact",
        "columns": "2",
        "show_code": True,
        "show_cabinet": False,
        "show_tag_id": True,
        "uppercase_title": True,
        "flip_180": False,
        "icon": "box",
    },
    "hazard_stripe": {
        "name": "Hazard / Caution",
        "layout": "hazard",
        "header_color": "red",
        "accent_color": "red",
        "border": "thick",
        "font_scale": "normal",
        "columns": "1",
        "show_code": True,
        "show_cabinet": True,
        "show_tag_id": False,
        "uppercase_title": True,
        "flip_180": False,
        "icon": "hazard",
    },
    "custom_rows": {
        "name": "Custom Rows",
        "layout": "custom",
        "header_color": "red",
        "accent_color": "red",
        "border": "thin",
        "font_scale": "normal",
        "columns": "1",
        "show_code": True,
        "show_cabinet": True,
        "show_tag_id": False,
        "uppercase_title": False,
        "flip_180": False,
        "icon": "none",
        "custom_bg": "white",
        "custom_rows": DEFAULT_CUSTOM_ROWS,
    },
}

DEFAULT_STYLE = {
    **STYLE_PRESETS["toolbox_pro"],
    "custom_bg": "white",
    "custom_rows": [dict(r) for r in DEFAULT_CUSTOM_ROWS],
}


def merge_style(style: dict[str, Any] | None) -> dict[str, Any]:
    out = dict(DEFAULT_STYLE)
    out["custom_rows"] = [dict(r) for r in DEFAULT_CUSTOM_ROWS]
    if isinstance(style, dict):
        preset = style.get("preset")
        if preset in STYLE_PRESETS:
            out.update(STYLE_PRESETS[preset])
        for k in DEFAULT_STYLE:
            if k in style and style[k] is not None:
                out[k] = style[k]
    out["custom_rows"] = sanitize_custom_rows(out.get("custom_rows"))
    if str(out.get("custom_bg") or "white").lower() not in ("white", "black", "red"):
        out["custom_bg"] = "white"
    return out


def _draw_items_grid(
    dr: ImageDraw.ImageDraw,
    items: list[str],
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    accent: tuple[int, int, int],
    columns: str,
    font_scale: str,
) -> None:
    if not items or y1 - y0 < 12:
        return
    use_two = (columns == "2") or (columns == "auto" and len(items) >= 4 and (x1 - x0) >= 140)
    sz = 10 if font_scale == "compact" else (13 if font_scale == "large" else 11)
    if use_two and sz > 11:
        sz = 10
    f = _font(sz, bold=False)
    row_h = sz + (3 if font_scale == "compact" else 4)
    avail_h = y1 - y0
    max_rows = max(1, avail_h // row_h)

    if use_two:
        mid_x = (x0 + x1) // 2
        col_w = mid_x - x0 - 4
        capacity = max_rows * 2
        shown = items[:capacity]
        rows_left = min(max_rows, (len(shown) + 1) // 2) if len(shown) > 1 else max_rows
        if len(shown) > rows_left:
            dr.line([mid_x - 2, y0 + 1, mid_x - 2, y1 - 2], fill=BLACK, width=1)
        for idx, item in enumerate(shown):
            col = 0 if idx < rows_left else 1
            row = idx if col == 0 else (idx - rows_left)
            ix = x0 if col == 0 else (mid_x + 2)
            iy = y0 + row * row_h
            dr.rectangle([ix, iy + sz // 2 - 1, ix + 2, iy + sz // 2 + 1], fill=accent)
            txt = _fit_text(dr, item, f, col_w - 6)
            dr.text((ix + 6, iy), txt, fill=BLACK, font=f)
        if len(items) > capacity:
            extra = f"+{len(items) - capacity}"
            ef = _font(9, bold=True)
            ew = _text_w(dr, extra, ef)
            dr.rectangle([x1 - ew - 6, y1 - 11, x1 - 1, y1 - 1], fill=accent)
            dr.text((x1 - ew - 3, y1 - 11), extra, fill=WHITE, font=ef)
    else:
        col_w = x1 - x0
        shown = items[:max_rows]
        for row, item in enumerate(shown):
            iy = y0 + row * row_h
            dr.rectangle([x0, iy + sz // 2 - 1, x0 + 3, iy + sz // 2 + 1], fill=accent)
            txt = _fit_text(dr, item, f, col_w - 8)
            dr.text((x0 + 7, iy), txt, fill=BLACK, font=f)
        if len(items) > max_rows:
            extra = f"+{len(items) - max_rows} more"
            ef = _font(9, bold=True)
            ew = _text_w(dr, extra, ef)
            dr.rectangle([x1 - ew - 6, y1 - 11, x1 - 1, y1 - 1], fill=accent)
            dr.text((x1 - ew - 3, y1 - 11), extra, fill=WHITE, font=ef)


def _expand_row_text(tpl: str, code: str, title: str, items_raw: str, cabinet: str, tag_id: str) -> str:
    s = tpl or ""
    s = s.replace("{code}", code).replace("{title}", title)
    s = s.replace("{items}", items_raw).replace("{cabinet}", cabinet)
    s = s.replace("{tag}", f"#{tag_id}" if tag_id else "")
    return s.strip()


def _wrap_lines(dr: ImageDraw.ImageDraw, text: str, font, max_w: int, max_lines: int = 4) -> list[str]:
    if not text:
        return []
    words = text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        cand = f"{cur} {w}".strip() if cur else w
        if _text_w(dr, cand, font) <= max_w:
            cur = cand
        else:
            if cur:
                lines.append(cur)
                if len(lines) >= max_lines:
                    break
            cur = _fit_text(dr, w, font, max_w)
    if cur and len(lines) < max_lines:
        lines.append(cur)
    return lines or [_fit_text(dr, text, font, max_w)]


def render_custom_rows(item: dict[str, Any], st: dict[str, Any]) -> tuple[Image.Image, int]:
    """Render user-defined stacked rows (text / 2-col split / divider) and return (image, used_height_px)."""
    border = str(st.get("border") or "thin")
    bw = 2 if border == "thick" else (1 if border == "thin" else 0)
    base_bg = _color(str(st.get("custom_bg") or "white"), WHITE)
    im = Image.new("RGB", (W, H), base_bg)
    dr = ImageDraw.Draw(im)
    dr.fontmode = "1"

    code = str(item.get("code") or "").strip().upper()[:8]
    title = str(item.get("title") or "").strip()
    if st.get("uppercase_title"):
        title = title.upper()
    items_raw = str(item.get("items") or "").strip()
    cabinet = str(item.get("cabinet") or "").strip().upper()
    tag_id = str(item.get("tag_id") or "").strip().upper()

    rows = sanitize_custom_rows(st.get("custom_rows"))
    y = bw
    pad_x = bw + 6
    inner_w = W - 2 * pad_x

    for row in rows:
        kind = row["kind"]
        fg = _color(row["fg"], BLACK)
        bg = _color(row["bg"], WHITE)
        pad = int(row["pad"])

        if kind == "divider":
            h_tot = max(2, pad * 2 + 2)
            if bg != base_bg:
                dr.rectangle([bw, y, W - 1 - bw, min(H - 1 - bw, y + h_tot - 1)], fill=bg)
            ly = y + h_tot // 2
            if ly < H - bw:
                dr.line([pad_x, ly, W - 1 - pad_x, ly], fill=fg, width=2)
            y += h_tot
            continue

        is_bold = row["weight"] == "bold"
        is_mono = row["weight"] == "mono"
        sz_req = int(row["size"])
        align = row["align"]
        left_txt = _expand_row_text(row["text"], code, title, items_raw, cabinet, tag_id)
        right_txt = _expand_row_text(row["right"], code, title, items_raw, cabinet, tag_id) if kind == "split" else ""

        if kind == "split":
            if sz_req <= 0:
                # Auto-fit combined split text on one line
                comb = f"{left_txt}  {right_txt}".strip()
                f = _best_font(dr, comb or "A", inner_w, 26, 10, bold=is_bold)
                if is_mono:
                    f = _font(getattr(f, "size", 14), bold=True, mono=True)
            else:
                f = _font(sz_req, bold=is_bold, mono=is_mono)
            lh = max(10, _text_h(dr, left_txt or right_txt or "Ag", f))
            h_tot = lh + pad * 2
            y1 = y + h_tot
            if bg != base_bg and y < H - bw:
                dr.rectangle([bw, y, W - 1 - bw, min(H - 1 - bw, y1 - 1)], fill=bg)
            rw = _text_w(dr, right_txt, f) if right_txt else 0
            avail_l = max(12, inner_w - (rw + 8 if rw else 0))
            lt_fit = _fit_text(dr, left_txt, f, avail_l)
            ty = y + pad - 1
            if ty < H - bw:
                if lt_fit:
                    dr.text((pad_x, ty), lt_fit, fill=fg, font=f)
                if right_txt:
                    rt_fit = _fit_text(dr, right_txt, f, inner_w)
                    dr.text((W - pad_x - _text_w(dr, rt_fit, f), ty), rt_fit, fill=fg, font=f)
            if row["rule"] and y1 - 1 < H - bw:
                rule_col = BLACK if bg != BLACK else WHITE
                dr.line([bw, y1 - 1, W - 1 - bw, y1 - 1], fill=rule_col, width=1)
            y = y1
        else:
            if sz_req <= 0:
                f = _best_font(dr, left_txt or "A", inner_w, 34, 10, bold=is_bold)
                if is_mono:
                    f = _font(getattr(f, "size", 14), bold=True, mono=True)
                lines = [_fit_text(dr, left_txt, f, inner_w)] if left_txt else [""]
            else:
                f = _font(sz_req, bold=is_bold, mono=is_mono)
                lines = _wrap_lines(dr, left_txt, f, inner_w, max_lines=4) if left_txt else [""]
            line_h = max(10, _text_h(dr, "Ag", f))
            gap = 2 if len(lines) > 1 else 0
            h_tot = len(lines) * line_h + max(0, len(lines) - 1) * gap + pad * 2
            y1 = y + h_tot
            if bg != base_bg and y < H - bw:
                dr.rectangle([bw, y, W - 1 - bw, min(H - 1 - bw, y1 - 1)], fill=bg)
            cy = y + pad - 1
            for ln in lines:
                if cy < H - bw and ln:
                    tw = _text_w(dr, ln, f)
                    if align == "center":
                        tx = (W - tw) // 2
                    elif align == "right":
                        tx = W - pad_x - tw
                    else:
                        tx = pad_x
                    dr.text((tx, cy), ln, fill=fg, font=f)
                cy += line_h + gap
            if row["rule"] and y1 - 1 < H - bw:
                rule_col = BLACK if bg != BLACK else WHITE
                dr.line([bw, y1 - 1, W - 1 - bw, y1 - 1], fill=rule_col, width=1)
            y = y1

    if bw:
        border_col = BLACK if base_bg != BLACK else WHITE
        dr.rectangle([0, 0, W - 1, H - 1], outline=border_col, width=bw)

    if st.get("flip_180"):
        im = im.rotate(180)
    return im, y + bw


def render_label_with_meta(item: dict[str, Any], style: dict[str, Any] | None = None) -> tuple[Image.Image, int]:
    st = merge_style(style)
    if str(st.get("layout") or "") == "custom":
        return render_custom_rows(item, st)
    return render_label(item, st), H


def render_label(item: dict[str, Any], style: dict[str, Any] | None = None) -> Image.Image:
    """Render one 212x104 landscape BWR label image."""
    st = merge_style(style)
    layout = str(st.get("layout") or "banner")
    if layout == "custom":
        im, _ = render_custom_rows(item, st)
        return im
    hdr_col = _color(str(st.get("header_color") or "red"), RED)
    acc_col = _color(str(st.get("accent_color") or "red"), RED)
    border = str(st.get("border") or "thick")
    font_scale = str(st.get("font_scale") or "normal")
    columns = str(st.get("columns") or "auto")
    show_code = bool(st.get("show_code", True))
    show_cab = bool(st.get("show_cabinet", True))
    show_tid = bool(st.get("show_tag_id", False))
    up_title = bool(st.get("uppercase_title", True))
    icon = str(item.get("icon") or st.get("icon") or "none")

    code = str(item.get("code") or "").strip().upper()[:6]
    title = str(item.get("title") or "UNTITLED DRAWER").strip()
    if up_title:
        title = title.upper()
    cabinet = str(item.get("cabinet") or "").strip().upper()
    tag_id = str(item.get("tag_id") or "").strip().upper()
    items = _parse_items(item.get("items"))

    im = Image.new("RGB", (W, H), WHITE)
    dr = ImageDraw.Draw(im)
    dr.fontmode = "1"  # Strict 1-bit crisp glass rendering — zero gray fringes!

    # Outer border
    bw = 2 if border == "thick" else (1 if border == "thin" else 0)
    if bw:
        dr.rectangle([0, 0, W - 1, H - 1], outline=BLACK, width=bw)

    footer_parts: list[str] = []
    if show_cab and cabinet:
        footer_parts.append(cabinet)
    if show_tid and tag_id:
        footer_parts.append(f"#{tag_id}")
    has_footer = bool(footer_parts) and layout != "compact"
    body_bottom = H - (16 if has_footer else 4)

    if layout == "split":
        # Left vertical badge column (drawer code + icon) | Right title + inventory
        left_w = 50 if (show_code and code) else 34
        dr.rectangle([bw, bw, left_w, H - 1 - bw], fill=hdr_col)
        fg_left = WHITE if hdr_col != WHITE else BLACK
        if hdr_col == WHITE:
            dr.line([left_w, bw, left_w, H - 1 - bw], fill=BLACK, width=2)
        if show_code and code:
            cf = _best_font(dr, code, left_w - 8, 22 if len(code) <= 2 else 16, 11, bold=True)
            cw = _text_w(dr, code, cf)
            ch = _text_h(dr, code, cf)
            cy = (H - ch) // 2 - (10 if icon != "none" else 4)
            dr.text(((left_w - cw) // 2 + 1, max(6, cy)), code, fill=fg_left, font=cf)
            if icon != "none":
                _draw_icon(dr, icon, (left_w - 16) // 2 + 1, H - 28, 16, fg_left, hdr_col)
        elif icon != "none":
            _draw_icon(dr, icon, (left_w - 20) // 2 + 1, (H - 20) // 2, 20, fg_left, hdr_col)

        rx0 = left_w + 6
        rx1 = W - 5
        tf_max = 17 if font_scale == "large" else (13 if font_scale == "compact" else 15)
        tf = _best_font(dr, title, rx1 - rx0, tf_max, 11, bold=True)
        dr.text((rx0, 5), _fit_text(dr, title, tf, rx1 - rx0), fill=BLACK, font=tf)
        th = _text_h(dr, title, tf)
        dr.line([rx0, 11 + th, rx1, 11 + th], fill=acc_col, width=2)
        _draw_items_grid(dr, items, rx0, 15 + th, rx1, body_bottom, acc_col, columns, font_scale)

    elif layout == "bold":
        # Big Bold Title: massive centered title + crisp subtitle/items
        top_y = 6
        if (show_code and code) or (show_cab and cabinet):
            top_txt = " · ".join(x for x in (code if show_code else "", cabinet if show_cab else "") if x)
            bf = _font(11, bold=True)
            dr.rectangle([bw + 3, bw + 3, W - 4 - bw, 20], fill=hdr_col)
            fg = WHITE if hdr_col != WHITE else BLACK
            tw = _text_w(dr, top_txt, bf)
            dr.text(((W - tw) // 2, 5), _fit_text(dr, top_txt, bf, W - 16), fill=fg, font=bf)
            top_y = 24
        # Auto-wrap title into 1 or 2 huge lines
        max_w = W - 16
        words = title.split()
        line1, line2 = title, ""
        if len(words) >= 2 and _text_w(dr, title, _font(22, bold=True)) > max_w:
            best_split = len(words) // 2
            line1 = " ".join(words[:best_split])
            line2 = " ".join(words[best_split:])
        if line2:
            f1 = _best_font(dr, line1, max_w, 24 if not items else 19, 13, bold=True)
            f2 = _best_font(dr, line2, max_w, 24 if not items else 19, 13, bold=True)
            f = f1 if f1.size <= f2.size else f2
            h1 = _text_h(dr, line1, f)
            y_mid = top_y + (4 if items else 10)
            w1 = _text_w(dr, line1, f)
            w2 = _text_w(dr, line2, f)
            dr.text(((W - w1) // 2, y_mid), _fit_text(dr, line1, f, max_w), fill=BLACK, font=f)
            dr.text(((W - w2) // 2, y_mid + h1 + 3), _fit_text(dr, line2, f, max_w), fill=BLACK, font=f)
            under_y = y_mid + 2 * h1 + 8
        else:
            f = _best_font(dr, line1, max_w, 30 if not items else 23, 14, bold=True)
            h1 = _text_h(dr, line1, f)
            w1 = _text_w(dr, line1, f)
            y_mid = top_y + (6 if items else max(6, (H - top_y - h1 - 12) // 2))
            dr.text(((W - w1) // 2, y_mid), _fit_text(dr, line1, f, max_w), fill=BLACK, font=f)
            under_y = y_mid + h1 + 5
        dr.line([18, under_y, W - 18, under_y], fill=acc_col, width=2)
        if items:
            sub = " · ".join(items)
            sf = _font(11, bold=False)
            sw = _text_w(dr, sub, sf)
            if sw <= W - 14:
                dr.text(((W - sw) // 2, under_y + 5), sub, fill=BLACK, font=sf)
            else:
                _draw_items_grid(dr, items, 8, under_y + 4, W - 8, H - 5, acc_col, "2", "compact")
        has_footer = False

    elif layout == "hazard":
        # Diagonal caution stripe bar at top + bold title + items
        bar_h = 12
        dr.rectangle([bw, bw, W - 1 - bw, bar_h], fill=WHITE)
        for sx in range(-bar_h, W + bar_h, 14):
            dr.polygon([(sx, bar_h), (sx + 7, bar_h), (sx + 7 + bar_h, bw), (sx + bar_h, bw)], fill=hdr_col)
        dr.line([bw, bar_h, W - 1 - bw, bar_h], fill=BLACK, width=2)

        tx = 8
        if icon != "none":
            _draw_icon(dr, icon, 7, bar_h + 5, 16, acc_col, WHITE)
            tx = 27
        right_lim = W - 8
        if show_code and code:
            cf = _font(12, bold=True, mono=True)
            cw = _text_w(dr, code, cf)
            dr.rectangle([W - cw - 12, bar_h + 4, W - 5, bar_h + 21], fill=BLACK)
            dr.text((W - cw - 9, bar_h + 6), code, fill=WHITE, font=cf)
            right_lim = W - cw - 16
        tf = _best_font(dr, title, right_lim - tx, 17, 11, bold=True)
        dr.text((tx, bar_h + 5), _fit_text(dr, title, tf, right_lim - tx), fill=BLACK, font=tf)
        dr.line([6, bar_h + 25, W - 7, bar_h + 25], fill=acc_col, width=1)
        _draw_items_grid(dr, items, 8, bar_h + 28, W - 8, body_bottom, acc_col, columns, font_scale)

    else:
        # "banner" (Toolbox Pro / Industrial Dark) & "compact"
        hdr_h = 22 if layout == "compact" else 27
        if hdr_col == WHITE:
            dr.rectangle([bw, bw, W - 1 - bw, hdr_h], fill=WHITE)
            dr.line([bw, hdr_h, W - 1 - bw, hdr_h], fill=BLACK, width=2)
            hdr_fg = BLACK
        else:
            dr.rectangle([bw, bw, W - 1 - bw, hdr_h], fill=hdr_col)
            hdr_fg = WHITE

        left_x = 7
        if icon != "none":
            isz = 14 if layout == "compact" else 16
            _draw_icon(dr, icon, left_x, (hdr_h - isz) // 2 + 1, isz, hdr_fg, hdr_col)
            left_x += isz + 5

        right_x = W - 6
        if show_code and code:
            cf = _font(11 if layout == "compact" else 12, bold=True, mono=True)
            cw = _text_w(dr, code, cf)
            bx0 = W - cw - 11
            by0 = 4
            by1 = hdr_h - 3
            pill_bg = WHITE if hdr_col != WHITE else acc_col
            pill_fg = BLACK if hdr_col != WHITE else WHITE
            dr.rectangle([bx0, by0, W - 5, by1], fill=pill_bg)
            dr.text((bx0 + 3, by0 + max(1, (by1 - by0 - _text_h(dr, code, cf)) // 2 - 1)), code, fill=pill_fg, font=cf)
            right_x = bx0 - 5

        tf_max = 13 if layout == "compact" else (18 if font_scale == "large" else 16)
        tf = _best_font(dr, title, right_x - left_x, tf_max, 10, bold=True)
        th = _text_h(dr, title, tf)
        dr.text((left_x, max(3, (hdr_h - th) // 2)), _fit_text(dr, title, tf, right_x - left_x), fill=hdr_fg, font=tf)

        _draw_items_grid(dr, items, 7, hdr_h + 5, W - 7, body_bottom, acc_col, columns, font_scale)

    # Clean footer bar (Cabinet / Tag ID)
    if has_footer:
        fy = H - 15
        fx0 = (left_w + 6) if layout == "split" else 6
        dr.line([fx0, fy, W - 7, fy], fill=BLACK, width=1)
        ff = _font(10, bold=True, mono=False)
        left_ft = cabinet if (show_cab and cabinet) else ""
        right_ft = f"#{tag_id}" if (show_tid and tag_id) else ""
        if left_ft:
            dr.text((fx0 + 1, fy + 2), _fit_text(dr, left_ft, ff, W - fx0 - 44), fill=acc_col, font=ff)
        if right_ft:
            rw = _text_w(dr, right_ft, ff)
            dr.text((W - rw - 7, fy + 2), right_ft, fill=BLACK, font=ff)

    if st.get("flip_180"):
        im = im.rotate(180)
    return im


def render_png_bytes(item: dict[str, Any], style: dict[str, Any] | None = None) -> bytes:
    im = render_label(item, style)
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def render_data_uri(item: dict[str, Any], style: dict[str, Any] | None = None) -> str:
    b64 = base64.b64encode(render_png_bytes(item, style)).decode("ascii")
    return f"data:image/png;base64,{b64}"


def render_data_uri_with_meta(item: dict[str, Any], style: dict[str, Any] | None = None) -> tuple[str, int]:
    im, used_h = render_label_with_meta(item, style)
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}", used_h


if __name__ == "__main__":
    sample = {
        "code": "D1",
        "title": "Metric Sockets",
        "items": "8-19mm 3/8\", Deep & Shallow, Ratchets, Extensions, Swivels, Spark Plug",
        "cabinet": "RED CHEST",
        "tag_id": "3772",
    }
    for k, pr in STYLE_PRESETS.items():
        img = render_label(sample, pr)
        assert img.size == (W, H)
    print(f"OK: {len(STYLE_PRESETS)} presets verified at {W}x{H}")
