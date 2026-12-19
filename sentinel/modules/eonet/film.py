"""EONET screen, OpenGL edition: a wireframe Earth that visits each event.

Layout (content rect):
  left   event feed list with category codes, selected row highlighted
  right  3D globe; the camera eases to face the selected event
  bottom-right callout card linked to the marker by a leader line
"""

from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from typing import List, Optional, Tuple

import numpy as np
import pygame

from sentinel.gl.gfx import look_at, perspective
from sentinel.gl.globe import Globe, LineBatch, camera_distance, facing_rotation, project, xyz
from sentinel.ui import kit

CATEGORY_CODES = {
    "wildfires": "FIRE", "severe storms": "STRM", "volcanoes": "VOLC", "sea and lake ice": "ICE",
    "floods": "FLOD", "earthquakes": "QUAK", "dust and haze": "DUST", "drought": "DRGT",
    "landslides": "SLID", "snow": "SNOW", "temperature extremes": "TEMP", "water color": "WATR",
    "manmade": "MMDE",
}
DWELL = 7.0  # seconds per event


def _code(category: str) -> str:
    return CATEGORY_CODES.get(category.lower(), category[:4].upper())


def _latlon(coords) -> Optional[Tuple[float, float]]:
    """EONET coordinates are [lon, lat] for points or nested rings for polygons."""
    c = coords
    while isinstance(c, (list, tuple)) and c and isinstance(c[0], (list, tuple)):
        c = c[0]
    if isinstance(c, (list, tuple)) and len(c) >= 2:
        try:
            return float(c[1]), float(c[0])
        except (TypeError, ValueError):
            return None
    return None


def _age(date: str) -> str:
    try:
        d = datetime.fromisoformat(date.replace("Z", "+00:00"))
    except ValueError:
        return "--"
    s = (datetime.now(timezone.utc) - d).total_seconds()
    days, hours = int(s // 86400), int(s % 86400 // 3600)
    return f"{days}D {hours:02d}H AGO" if days else f"{hours}H {int(s % 3600 // 60):02d}M AGO"


SHORTEN = [("PRESCRIBED FIRE", "RX BURN"), ("TROPICAL CYCLONE", "CYCLONE"), ("TROPICAL STORM", "T.STORM"),
           ("WILDFIRE", "FIRE"), ("VOLCANO", "VOLC"), ("ICEBERG", "BERG")]


def short_title(e: dict) -> str:
    """Event name without the noise: quakes keep magnitude and place, others drop the category word."""
    title = " ".join(str(e.get("title", "?")).upper().split())
    mag = e.get("magnitude")
    if mag is not None:
        place = title.split(" OF ", 1)[1] if " OF " in title else title.split(" - ")[-1]
        return f"M{float(mag):.1f} {place}"
    for a, b in SHORTEN:
        title = title.replace(a, b)
    return title


def clip_words(text: str, n: int) -> str:
    """Cut at a word boundary so nothing ends mid-word."""
    if len(text) <= n:
        return text
    cut = text[:n + 1].rsplit(" ", 1)[0]
    if "," in cut:  # "KIMBE, PAPUA NEW" -> "KIMBE": never half a place name
        cut = cut.rsplit(",", 1)[0]
    cut = cut.rstrip(",;- ")
    return cut if len(cut) >= n * 0.35 else text[:n]


def _fmt_latlon(lat: float, lon: float) -> str:
    return f"{abs(lat):05.2f}{'N' if lat >= 0 else 'S'} {abs(lon):06.2f}{'E' if lon >= 0 else 'W'}"


class EonetView:
    def __init__(self):
        self.globe: Optional[Globe] = None
        self.sel = 0
        self.sel_t = time.monotonic()
        self.view_lat, self.view_lon = 10.0, -60.0
        self.mvp = np.eye(4, dtype=np.float32)
        self.model = np.eye(4, dtype=np.float32)
        self.globe_rect = pygame.Rect(0, 0, 1, 1)

    # ---------------------------------------------------------------- data
    @staticmethod
    def located(events: List[dict]) -> List[Tuple[dict, float, float]]:
        out = []
        for e in events:
            ll = _latlon(e.get("coordinates"))
            if ll:
                out.append((e, ll[0], ll[1]))
        return out

    def update(self, dt: float, events: List[dict]):
        ev = self.located(events)
        if not ev:
            self.view_lon += dt * 6
            return
        if time.monotonic() - self.sel_t > DWELL:
            self.sel = (self.sel + 1) % len(ev)
            self.sel_t = time.monotonic()
        self.sel %= len(ev)
        _, lat, lon = ev[self.sel]
        lat = max(-50.0, min(50.0, lat))  # keep the tilt pleasant
        k = 1 - math.exp(-dt * 2.2)
        dlon = (lon - self.view_lon + 540) % 360 - 180
        self.view_lon += dlon * k
        self.view_lat += (lat - self.view_lat) * k

    # ---------------------------------------------------------------- 3D
    def render_gl(self, gl, events: List[dict], color, rect: pygame.Rect, out_size) -> bool:
        if self.globe is None:
            self.globe = Globe(gl.ctx, color)
        self.globe_rect = rect
        ev = self.located(events)
        t = time.monotonic()

        c = [v / 255 for v in color]
        amber = [v / 255 for v in kit.AMBER]
        # markers sit still on the globe: rebuild them only when the events, selection or colour change
        key = (tuple((round(lat, 3), round(lon, 3), e.get("magnitude")) for e, lat, lon in ev), self.sel, tuple(color))
        if key != getattr(self, "_marker_key", None):
            static = LineBatch()
            for i, (e, lat, lon) in enumerate(ev):
                sel = i == self.sel
                col = amber if sel else c
                mag = e.get("magnitude")
                if mag:  # earthquakes: concentric rings sized by magnitude
                    rr = 2.2 + max(0.0, mag - 4.0) * 1.6
                    static.surface_circle(lat, lon, rr, col, n=20)
                    static.surface_circle(lat, lon, rr * 0.5, col, n=12)
                    continue
                static.surface_circle(lat, lon, 2.6 if sel else 1.8, col, n=16)
                if sel:
                    static.seg(xyz(lat, lon, 1.0), xyz(lat, lon, 1.18), amber)
            self._marker_key = key
            self._markers = (list(static.chunks), static.count)
        batch = LineBatch()
        batch.chunks, batch.count = list(self._markers[0]), self._markers[1]
        if ev and not ev[self.sel][0].get("magnitude"):
            _, lat, lon = ev[self.sel]
            phase = (t * 0.8) % 1.0
            batch.surface_circle(lat, lon, 2 + 9 * phase, [v * (1 - phase) for v in amber], n=40)

        self.model = facing_rotation(self.view_lat, self.view_lon)
        dist = camera_distance(min(rect.height, rect.width) * 0.46, out_size[1], 36)
        eye = np.array([0.0, 0.0, dist], np.float32)
        proj = perspective(36, out_size[0] / out_size[1], 0.5, 50)
        shift = np.eye(4, dtype=np.float32)
        shift[0, 3] = rect.centerx / out_size[0] * 2 - 1
        shift[1, 3] = 1 - rect.centery / out_size[1] * 2
        self.mvp = shift @ proj @ look_at(eye, (0, 0, 0))
        gl.begin_scene(hi=True, line_width=2.0, clip=rect.inflate(0, 60).move(0, 30))
        # The eye is fixed; express it in model space for the hidden-line test.
        self.globe.render(self.mvp, self.model, eye, batch, tint=color)
        return True

    def screen_of(self, lat, lon, r=1.0, size=(640, 480)):
        p = self.model @ np.array([*xyz(lat, lon, r), 1.0], np.float32)
        return project(self.mvp, p[:3], size)

    # ---------------------------------------------------------------- HUD
    def render_hud(self, surface: pygame.Surface, events: List[dict], app):
        color = app.current_theme_color
        t = app.section_time
        cr = app.content_rect
        ev = self.located(events)

        left = pygame.Rect(cr.left, cr.top, 228, cr.height)
        content = kit.panel(surface, left, "EVENT FEED", color, t, code=f"{len(ev):02d} ACTIVE")
        rows = []
        for e, lat, lon in ev:
            rows.append((f"{_code(e.get('category', '')):<4} {clip_words(short_title(e), 21)}", ""))
        kit.list_rows(surface, content.inflate(0, -30).move(0, -15), rows, color, t, selected=self.sel, row_h=19)

        # category tally at the bottom of the feed
        counts = {}
        for e, _, _ in ev:
            k = _code(e.get("category", ""))
            counts[k] = counts.get(k, 0) + 1
        x = content.left
        for k, n in sorted(counts.items(), key=lambda kv: -kv[1])[:4]:
            r = kit.text(surface, f"{k} {n:02d}", (x, left.bottom - 18), kit.dim(color), "xs")
            x = r.right + 10

        if not ev:
            kit.text(surface, kit.typed("AWAITING EONET FEED...", t, 0.5), (cr.centerx + 80, cr.centery), color, "m", "center")
            return
        e, lat, lon = ev[self.sel]
        size = surface.get_size()
        tip = self.screen_of(lat, lon, 1.18, size)
        card = pygame.Rect(cr.right - 250, cr.bottom - 96, 250, 96)
        ease_in = kit.ease(time.monotonic() - self.sel_t, 0.3, 0.4)
        if tip and ease_in > 0:
            elbow = (card.left - 14, card.top + 14)
            pygame.draw.line(surface, kit.AMBER, tip, elbow, 2)
            pygame.draw.line(surface, kit.AMBER, elbow, (card.left, elbow[1]), 2)
            surface.fill(kit.AMBER, (tip[0] - 2, tip[1] - 2, 5, 5))
        st = time.monotonic() - self.sel_t
        kit.brackets(surface, card, kit.AMBER, progress=ease_in)
        if ease_in > 0:
            kit.text(surface, _code(e.get("category", "")) + " // " + e.get("category", "").upper(),
                     (card.left + 10, card.top + 6), kit.AMBER, "s")
            kit.text(surface, kit.typed(clip_words(short_title(e), 22), st, 0.4, 60),
                     (card.left + 10, card.top + 24), kit.INK, "m")
            kit.text(surface, _fmt_latlon(lat, lon), (card.left + 10, card.top + 50), color, "s")
            kit.text(surface, _age(e.get("date", "")), (card.right - 10, card.top + 50), color, "s", "topright")
            extra = ""
            if e.get("depth_km") is not None:
                extra = f"   DEPTH {e['depth_km']:.0f} KM"
            kit.text(surface, str(e.get("date", ""))[:16].replace("T", " ") + " UTC" + extra,
                     (card.left + 10, card.top + 70), kit.dim(color), "xs")
        app.status_line = f"TRACKING {len(ev)} NATURAL EVENTS // SOURCES NASA EONET + USGS"
