"""Sentinel visual language: one set of fonts, colours and drawing primitives.

Every screen is drawn with these pieces so the whole app reads as one
instrument panel. Design rules (the output is a real CRT through a composite
converter):

* Lines are at least 2 px tall when horizontal-ish and thin detail is avoided:
  interlaced video makes 1 px horizontal lines flicker.
* Text uses VT323 at a few fixed sizes, antialiased (hard 1 px strokes vanish
  on composite); labels are dim, values are bright. Dim shades keep luminance.
* Panels are open frames (corner brackets), never filled boxes.
* Everything animates in when a screen appears (see :func:`ease` / :func:`typed`).
* Content stays inside the safe area, which leaves room for CRT overscan.
"""

from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Optional, Sequence, Tuple

import pygame

Color = Tuple[int, int, int]
FONT_PATH = Path(__file__).resolve().parents[1] / "assets" / "fonts" / "VT323-Regular.ttf"

INK = (215, 255, 225)       # near-white for primary values
AMBER = (255, 176, 0)
RED = (255, 60, 40)

SIZES = {"xs": 14, "s": 16, "m": 20, "l": 26, "xl": 36, "xxl": 54}


@lru_cache(maxsize=None)
def font(size: str | int) -> pygame.font.Font:
    px = SIZES.get(size, size) if isinstance(size, str) else size
    return pygame.font.Font(str(FONT_PATH), int(px))


def scale(color: Color, k: float) -> Color:
    return (int(color[0] * k), int(color[1] * k), int(color[2] * k))


_SHADES: "dict[tuple, Color]" = {}


def _lift(color: Color, k: float, floor: int) -> Color:
    """Darker shade that keeps luminance: composite video carries detail only in luma,
    so a plain scaled-down green turns to mush on the CRT. Cached: HUDs ask thousands of times a frame."""
    key = (color[0], color[1], color[2], k)
    out = _SHADES.get(key)
    if out is None:
        out = _SHADES[key] = tuple(min(255, int(c * k + floor)) for c in color[:3])  # type: ignore[assignment]
    return out


def dim(color: Color) -> Color:
    return _lift(color, 0.62, 38)


def faint(color: Color) -> Color:
    return _lift(color, 0.36, 22)


# ---------------------------------------------------------------- animation
def ease(t: float, delay: float = 0.0, dur: float = 0.5) -> float:
    """0..1 ease-out progress for an element that starts ``delay`` s after show."""
    x = (t - delay) / max(dur, 1e-6)
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    return 1 - (1 - x) ** 3


def typed(text: str, t: float, delay: float = 0.0, cps: float = 70.0) -> str:
    """Typewriter reveal: the part of ``text`` visible at time ``t``."""
    n = int(max(0.0, t - delay) * cps)
    if n >= len(text):
        return text
    return text[:n] + ("_" if int(t * 8) % 2 == 0 else "")


def blink(t: float, hz: float = 1.0) -> bool:
    return (t * hz) % 1.0 < 0.5


# ---------------------------------------------------------------- text
_TEXT_CACHE: "dict[tuple, pygame.Surface]" = {}


def _render(s: str, size, color) -> pygame.Surface:
    """Rendered text, cached: most HUD strings repeat frame after frame."""
    key = (s, size, tuple(color))
    img = _TEXT_CACHE.get(key)
    if img is None:
        if len(_TEXT_CACHE) > 2000:
            _TEXT_CACHE.clear()
        img = _TEXT_CACHE[key] = font(size).render(s, True, color)  # antialiased: thicker strokes survive composite
    return img


def text(surface: pygame.Surface, s: str, pos, color: Color, size="s", anchor="topleft") -> pygame.Rect:
    img = _render(s, size, color)
    r = img.get_rect(**{anchor: pos})
    surface.blit(img, r)
    return r


_WIDTHS: "dict[tuple, int]" = {}


def text_width(s: str, size="s") -> int:
    key = (s, size)
    w = _WIDTHS.get(key)
    if w is None:
        if len(_WIDTHS) > 4000:
            _WIDTHS.clear()
        w = _WIDTHS[key] = font(size).size(s)[0]
    return w


# ---------------------------------------------------------------- frames
def brackets(surface, rect: pygame.Rect, color: Color, arm: int = 10, width: int = 2, progress: float = 1.0):
    """Open corner brackets around ``rect``; ``progress`` grows them in."""
    if progress <= 0:
        return
    a = max(2, int(arm * progress))
    x0, y0, x1, y1 = rect.left, rect.top, rect.right - 1, rect.bottom - 1
    for (cx, cy, sx, sy) in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
        pygame.draw.line(surface, color, (cx, cy), (cx + sx * a, cy), width)
        pygame.draw.line(surface, color, (cx, cy), (cx, cy + sy * a), width)


def rule(surface, x0: int, x1: int, y: int, color: Color, progress: float = 1.0, width: int = 2):
    if progress <= 0:
        return
    pygame.draw.line(surface, color, (x0, y), (x0 + int((x1 - x0) * progress), y), width)


def ticks(surface, x0: int, x1: int, y: int, color: Color, step: int = 8, major: int = 5, h: int = 3):
    """Ruler ticks along a horizontal line."""
    for i, x in enumerate(range(x0, x1 + 1, step)):
        hh = h * 2 if i % major == 0 else h
        pygame.draw.line(surface, color, (x, y), (x, y + hh), 1)


def panel(surface, rect: pygame.Rect, title: str, color: Color, t: float = 9.0,
          code: str = "", delay: float = 0.0) -> pygame.Rect:
    """Titled open panel. Returns the content rect below the title."""
    p = ease(t, delay, 0.45)
    brackets(surface, rect, color, progress=p)
    if p <= 0:
        return rect.inflate(-16, -16)
    tr = text(surface, typed(title.upper(), t, delay + 0.1), (rect.left + 10, rect.top + 4), color, "s")
    if code:
        text(surface, code, (rect.right - 10, rect.top + 6), dim(color), "xs", "topright")
    rule(surface, rect.left + 10, rect.right - 10, rect.top + 24, faint(color), p, 2)
    return pygame.Rect(rect.left + 10, rect.top + 32, rect.width - 20, rect.height - 40)


def kv(surface, x: int, y: int, w: int, label: str, value: str, color: Color,
       value_color: Optional[Color] = None, size="m") -> int:
    """Label on the left, value right-aligned, dotted leader between. Returns next y."""
    text(surface, label.upper(), (x, y + 4), dim(color), "s")
    vr = text(surface, value, (x + w, y), value_color or INK, size, "topright")
    lx0 = x + text_width(label.upper(), "s") + 6
    for px in range(lx0, vr.left - 6, 6):
        surface.fill(faint(color), (px, y + 15, 2, 2))
    return y + font(size).get_height() + 2


def big(surface, pos, value: str, unit: str, color: Color, size="xl") -> pygame.Rect:
    r = text(surface, value, pos, INK, size)
    text(surface, unit.upper(), (r.right + 6, r.bottom - 22), dim(color), "s")
    return r


def meter(surface, rect: pygame.Rect, frac: float, color: Color, segments: int = 20):
    """Segmented horizontal bar."""
    frac = min(max(frac, 0.0), 1.0)
    gap = 2
    w = (rect.width - gap * (segments - 1)) / segments
    lit = round(frac * segments)
    for i in range(segments):
        c = color if i < lit else faint(color)
        surface.fill(c, (rect.left + int(i * (w + gap)), rect.top, max(1, int(w)), rect.height))


def sparkline(surface, rect: pygame.Rect, values: Sequence[float], color: Color, lo=None, hi=None):
    if len(values) < 2:
        return
    lo = min(values) if lo is None else lo
    hi = max(values) if hi is None else hi
    span = (hi - lo) or 1.0
    pts = [(rect.left + i * (rect.width - 1) / (len(values) - 1),
            rect.bottom - 1 - (v - lo) / span * (rect.height - 1)) for i, v in enumerate(values)]
    pygame.draw.lines(surface, color, False, pts, 2)


def crosshair(surface, center, color: Color, r: int = 8, gap: int = 3):
    x, y = center
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        pygame.draw.line(surface, color, (x + dx * gap, y + dy * gap), (x + dx * r, y + dy * r), 2)


def target_box(surface, rect: pygame.Rect, color: Color, t: float, label: str = ""):
    """Animated lock-on brackets for a detection."""
    pulse = 1 + 0.08 * math.sin(t * 6)
    r = rect.inflate(int(rect.width * (pulse - 1)), int(rect.height * (pulse - 1)))
    brackets(surface, r, color, arm=max(6, min(r.width, r.height) // 4))
    if label:
        tr = text(surface, label.upper(), (r.left, r.top - 18), color, "s")
        pygame.draw.line(surface, color, (r.left, r.top - 2), (tr.right, r.top - 2), 2)


def list_rows(surface, rect: pygame.Rect, rows: Iterable[Tuple[str, str]], color: Color,
              t: float = 9.0, selected: int = -1, row_h: int = 20, delay: float = 0.2):
    y = rect.top
    for i, (left, right) in enumerate(rows):
        if y + row_h > rect.bottom:
            break
        p = ease(t, delay + i * 0.06, 0.3)
        if p <= 0:
            break
        col = INK if i == selected else color
        if i == selected:
            surface.fill(faint(color), (rect.left - 4, y - 1, rect.width + 8, row_h))
        text(surface, left, (rect.left, y), col, "s")
        text(surface, right, (rect.right, y), dim(color) if i != selected else INK, "s", "topright")
        y += row_h


def clip_words(text: str, n: int) -> str:
    """Cut at a word boundary so nothing ends mid-word."""
    if len(text) <= n:
        return text
    cut = text[:n + 1].rsplit(" ", 1)[0]
    if "," in cut:  # "KIMBE, PAPUA NEW" -> "KIMBE": never half a place name
        cut = cut.rsplit(",", 1)[0]
    cut = cut.rstrip(",;- ")
    return cut if len(cut) >= n * 0.35 else text[:n]
