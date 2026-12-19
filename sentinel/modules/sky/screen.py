"""SKY screen: the sky over home right now, as a planisphere.

Zenith at the centre, horizon on the rim (north up, east left, as when
looking up). Stars from the Bright Star Catalogue, constellation figures,
the Moon with its phase and the naked-eye planets. A reticle cycles
through the brightest objects above the horizon with a callout card.
The static layer is redrawn every few seconds, not every frame.
"""

from __future__ import annotations

import math
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
import pygame

from sentinel.core import ScreenModule
from sentinel.modules.common.feed import home_location
from sentinel.ui import kit

from . import ephem

ASSET = Path(__file__).resolve().parents[2] / "assets" / "geo" / "sky.npz"
REDRAW_S = 20.0
DWELL = 6.0
NIGHT_HOUR = 22  # in daylight the chart shows tonight at this local hour


def chart_time(now: float, sun_alt_now: float) -> float:
    """Now when it is dark enough to see stars, otherwise tonight at NIGHT_HOUR."""
    if sun_alt_now <= -6:
        return now
    d = datetime.fromtimestamp(now).replace(hour=NIGHT_HOUR, minute=0, second=0, microsecond=0)
    if d.timestamp() <= now:
        d += timedelta(days=1)
    return d.timestamp()

STAR_NAMES = {
    2491: "SIRIUS", 2326: "CANOPUS", 5340: "ARCTURUS", 5459: "RIGIL KENT", 7001: "VEGA", 1708: "CAPELLA",
    1713: "RIGEL", 2943: "PROCYON", 472: "ACHERNAR", 2061: "BETELGEUSE", 5267: "HADAR", 7557: "ALTAIR",
    4730: "ACRUX", 1457: "ALDEBARAN", 6134: "ANTARES", 5056: "SPICA", 2990: "POLLUX", 8728: "FOMALHAUT",
    7924: "DENEB", 4853: "MIMOSA", 3982: "REGULUS", 2618: "ADHARA", 2891: "CASTOR", 6527: "SHAULA",
    4763: "GACRUX", 1790: "BELLATRIX", 1903: "ALNILAM", 3685: "MIAPLACIDUS", 7790: "PEACOCK", 8425: "ALNAIR",
}
PLANET_INFO = {
    "MERCURY": "INNER PLANET // 0.39 AU",
    "VENUS": "INNER PLANET // 0.72 AU",
    "MARS": "OUTER PLANET // 1.52 AU",
    "JUPITER": "GAS GIANT // 5.2 AU",
    "SATURN": "GAS GIANT // 9.6 AU",
    "MOON": "NATURAL SATELLITE // 384 400 KM",
}


def moon_phase_name(f: float) -> str:
    a = abs(f)
    waxing = f >= 0
    if a < 0.03:
        return "NEW MOON"
    if a > 0.97:
        return "FULL MOON"
    if 0.4 < a < 0.6:
        return "FIRST QUARTER" if waxing else "LAST QUARTER"
    return ("WAXING " if waxing else "WANING ") + ("CRESCENT" if a < 0.5 else "GIBBOUS")


def draw_moon(surface, c, r, f, color):
    """Moon disc with the lit part filled; ``f`` is +/- illuminated fraction."""
    pygame.draw.circle(surface, kit.faint(color), c, r)
    a = abs(f)
    k = 1 - 2 * a  # terminator ellipse half-width as a fraction of r
    pts = []
    side = 1 if f >= 0 else -1  # waxing lit on the right (southern view is flipped, fine for an icon)
    for i in range(25):
        th = -math.pi / 2 + math.pi * i / 24
        pts.append((c[0] + side * r * math.cos(th), c[1] + r * math.sin(th)))
    for i in range(25):
        th = math.pi / 2 - math.pi * i / 24
        pts.append((c[0] + side * r * k * math.cos(th), c[1] + r * math.sin(th)))
    if a > 0.02:
        pygame.draw.polygon(surface, kit.INK, pts)
    pygame.draw.circle(surface, color, c, r, 1)


class SkyModule(ScreenModule):
    slug = "sky"

    def __init__(self, config: Optional[dict] = None) -> None:
        super().__init__(config=config)
        self.lat = self.lon = 0.0
        d = np.load(ASSET)
        self.stars = d["stars"]
        self.lines = d["lines"]
        self.svec = self._vec(self.stars[:, 0], self.stars[:, 1])
        self.lvec = (self._vec(self.lines[:, 0, 0], self.lines[:, 0, 1]), self._vec(self.lines[:, 1, 0], self.lines[:, 1, 1]))
        self.layer: Optional[pygame.Surface] = None
        self.layer_t = 0.0
        self.layer_color = None
        self.bodies = {}
        self.now_bodies = {}
        self.chart_t = 0.0
        self.live = True
        self.moon_f = 0.0
        self.targets: List[Tuple[str, float, float, float]] = []
        self.events = []
        self.events_t = 0.0

    @staticmethod
    def _vec(ra, dec):
        ra, dec = np.radians(ra), np.radians(dec)
        return np.stack([np.cos(dec) * np.cos(ra), np.cos(dec) * np.sin(ra), np.sin(dec)], 1).astype(np.float32)

    def on_load(self) -> None:
        self.lat, self.lon = home_location(self)

    def on_show(self) -> None:
        if self.app:
            self.app.header_title_text = "S.E.N.T.I.N.E.L. // SKY"

    # ------------------------------------------------------------ geometry
    def _chart(self):
        cr = self.app.content_rect
        r = min(cr.height // 2 - 26, (cr.width - 250) // 2)
        return (cr.left + r + 24, cr.centery), r

    def _project(self, m, v, c, r):
        enu = v @ m.T
        alt = np.degrees(np.arcsin(np.clip(enu[:, 2], -1, 1)))
        az = np.arctan2(enu[:, 0], enu[:, 1])
        rho = (90 - alt) / 90 * r
        return c[0] - rho * np.sin(az), c[1] - rho * np.cos(az), alt

    def _scan_events(self, now):
        """Next sunrise/sunset/moonrise/moonset within 24 h (10-minute scan)."""
        out = []
        prev = None
        for k in range(0, 24 * 6 + 1):
            t = now + k * 600
            b, _ = ephem.bodies(t, self.lat, self.lon)
            cur = (b["SUN"].alt > -0.83, b["MOON"].alt > 0.1)
            if prev is not None:
                for i, name in enumerate(("SUN", "MOON")):
                    if cur[i] != prev[i] and not any(e[1].startswith(name) and e[1].endswith("RISE" if cur[i] else "SET") for e in out):
                        out.append((t, f"{name}{'RISE' if cur[i] else 'SET'}"))
            prev = cur
        return sorted(out)[:4]

    def update(self, dt: float) -> None:
        if not self.active:
            return
        now = time.time()
        if now - self.events_t > 300:
            self.events = self._scan_events(now)
            self.events_t = now

    def _rebuild(self, color, target: pygame.Surface):
        now = time.time()
        c0, r = self._chart()
        # the layer covers only the chart and shares the HUD's pixel format (fast blits on the Pi)
        self.layer_pos = (c0[0] - r - 4, c0[1] - r - 4)
        c = (r + 4, r + 4)
        layer = pygame.Surface((2 * r + 8, 2 * r + 8), pygame.SRCALPHA, target)
        layer.fill((0, 0, 0, 0))
        self.now_bodies, _ = ephem.bodies(now, self.lat, self.lon)
        ct = chart_time(now, self.now_bodies["SUN"].alt)
        self.chart_t, self.live = ct, ct == now
        m = ephem.horizon_matrix(ct, self.lat, self.lon)
        self.bodies, self.moon_f = ephem.bodies(ct, self.lat, self.lon)
        daylight = self.bodies["SUN"].alt > -6

        # grid: altitude rings and azimuth spokes
        for alt in (30, 60):
            pygame.draw.circle(layer, kit.faint(color), c, int((90 - alt) / 90 * r), 1)
        for az in range(0, 360, 30):
            a = math.radians(az)
            pygame.draw.line(layer, kit.faint(color), c, (c[0] - r * math.sin(a), c[1] - r * math.cos(a)), 1)
        # constellation figures
        x0, y0, a0 = self._project(m, self.lvec[0], c, r)
        x1, y1, a1 = self._project(m, self.lvec[1], c, r)
        line_col = kit.scale(color, 0.42 if not daylight else 0.2)
        for i in np.nonzero((a0 > 0) & (a1 > 0))[0]:
            pygame.draw.line(layer, line_col, (float(x0[i]), float(y0[i])), (float(x1[i]), float(y1[i])), 1)
        # stars, faint first so bright ones sit on top
        xs, ys, alts = self._project(m, self.svec, c, r)
        mags = self.stars[:, 2]
        vis = np.nonzero(alts > 0)[0]
        vis = vis[np.argsort(-mags[vis])]
        lim = 3.0 if daylight else 9.9
        for i in vis:
            mg = mags[i]
            if mg > lim:
                continue
            p = (int(xs[i]), int(ys[i]))
            if mg < 0.5:
                pygame.draw.circle(layer, kit.INK, p, 3)
            elif mg < 1.5:
                pygame.draw.circle(layer, kit.INK, p, 2)
            elif mg < 2.5:
                layer.fill(kit.INK, (p[0] - 1, p[1] - 1, 2, 2))
            elif mg < 3.8:
                layer.fill(color, (p[0], p[1], 2, 1))
            else:
                layer.fill(kit.dim(color), (p[0], p[1], 1, 1))
        # targets: named bright stars and the bodies above the horizon
        targets = []
        for i in vis:
            hr = int(self.stars[i, 3])
            if hr in STAR_NAMES and mags[i] < 1.6:
                targets.append((STAR_NAMES[hr], float(mags[i]), float(xs[i]) + self.layer_pos[0], float(ys[i]) + self.layer_pos[1], float(alts[i])))
        targets.sort(key=lambda x: x[1])
        bodies = []  # the Moon and planets always make the list
        for name, b in self.bodies.items():
            if name == "SUN" or b.alt <= 0:
                continue
            v = ephem.radec_vec(b.ra, b.dec)[None, :].astype(np.float32)
            bx, by, _ = self._project(m, v, c0, r)
            bodies.append((name, b.mag, float(bx[0]), float(by[0]), b.alt))
        self.targets = sorted(bodies + targets[:max(4, 10 - len(bodies))], key=lambda x: x[1])
        self.layer = layer
        self.layer_t = now
        self.layer_color = color
        self._m = m

    # ------------------------------------------------------------ HUD
    def render(self, surface: pygame.Surface) -> None:  # pragma: no cover - Pygame rendering
        app = self.app
        if not app:
            return
        color = app.current_theme_color
        t = app.section_time
        if self.layer is None or time.time() - self.layer_t > REDRAW_S or self.layer_color != color:
            self._rebuild(color, surface)
        c, r = self._chart()

        # rim with azimuth ticks and cardinal letters (drawn live for the intro sweep)
        prog = kit.ease(t, 0.0, 0.8)
        pygame.draw.arc(surface, color, (c[0] - r, c[1] - r, 2 * r, 2 * r), math.pi / 2, math.pi / 2 + 2 * math.pi * prog, 2)
        for az in range(0, int(360 * prog), 5):
            a = math.radians(az)
            k = 8 if az % 45 == 0 else 5 if az % 15 == 0 else 3
            pygame.draw.line(surface, color if az % 15 == 0 else kit.dim(color),
                             (c[0] - r * math.sin(a), c[1] - r * math.cos(a)), (c[0] - (r + k) * math.sin(a), c[1] - (r + k) * math.cos(a)), 1)
        for name, az in (("N", 0), ("E", 90), ("S", 180), ("W", 270)):
            a = math.radians(az)
            kit.text(surface, name, (c[0] - (r + 18) * math.sin(a), c[1] - (r + 18) * math.cos(a)),
                     kit.INK if name == "N" else color, "m", "center")
        if t > 0.5:
            if t < 1.6:
                # reveal the static layer with a growing circle from the zenith
                rr = int(r * kit.ease(t, 0.5, 1.0)) + 2
                mask = pygame.Surface((2 * rr, 2 * rr), pygame.SRCALPHA)
                lx, ly = self.layer_pos
                mask.blit(self.layer, (0, 0), (c[0] - rr - lx, c[1] - rr - ly, 2 * rr, 2 * rr))
                hole = pygame.Surface((2 * rr, 2 * rr), pygame.SRCALPHA)
                pygame.draw.circle(hole, (255, 255, 255, 255), (rr, rr), rr)
                mask.blit(hole, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
                surface.blit(mask, (c[0] - rr, c[1] - rr))
                pygame.draw.circle(surface, kit.dim(color), c, rr, 1)
            else:
                surface.blit(self.layer, self.layer_pos)

        # planets, moon and bright stars, labelled without overlaps (bodies first)
        placed: List[pygame.Rect] = []

        def label(text, x, y, col, offsets):
            w, h = kit.text_width(text, "xs"), 13
            for dx, dy in offsets:
                rx = x + dx if dx >= 0 else x + dx - w
                rect = pygame.Rect(int(rx), int(y + dy), w, h)
                if rect.collidelist(placed) < 0:
                    placed.append(rect.inflate(4, 2))
                    kit.text(surface, text, rect.topleft, col, "xs")
                    return

        order = sorted(self.targets, key=lambda tg: 0 if tg[0] in ephem.PLANETS or tg[0] == "MOON" else 1)
        for name, mag, x, y, alt in order:
            if name in ephem.PLANETS:
                pygame.draw.circle(surface, kit.AMBER, (int(x), int(y)), 3)
                label(name, x, y, kit.AMBER, ((6, -7), (6, 3), (-6, -7), (-6, 3)))
            elif name == "MOON":
                draw_moon(surface, (int(x), int(y)), 7, self.moon_f, color)
                label("MOON", x, y, kit.INK, ((10, -7), (-10, -7), (10, 3)))
            elif name in STAR_NAMES.values():
                label(name, x, y, kit.dim(color), ((5, 2), (5, -13), (-5, 2), (-5, -13)))
        if not self.live:
            kit.text(surface, f"TONIGHT {NIGHT_HOUR:02d}:00", (c[0] - r - 2, c[1] - r - 6), kit.AMBER, "xs")

        # reticle cycling through targets
        tgt = None
        if self.targets and t > 1.6:
            k = int((t - 1.6) // DWELL) % len(self.targets)
            tgt = self.targets[k]
            ph = ((t - 1.6) % DWELL)
            name, mag, x, y, alt = tgt
            rr = int(10 + 18 * max(0.0, 1 - ph * 2.5))
            kit.crosshair(surface, (int(x), int(y)), kit.AMBER, rr, 4)
            pygame.draw.circle(surface, kit.AMBER, (int(x), int(y)), rr, 1)

        # ---- panel
        cr = app.content_rect
        panel = pygame.Rect(cr.right - 206, cr.top, 206, cr.height)
        body = kit.panel(surface, panel, "SKY TONIGHT", color, t, code="LIVE" if self.live else f"AT {NIGHT_HOUR:02d}:00")
        sun = self.now_bodies.get("SUN")
        y = body.top
        if sun:
            state = ephem.twilight(sun.alt)
            kit.text(surface, kit.typed(state, t, 0.2), (body.left, y), kit.AMBER if sun.alt > -6 else kit.INK, "m")
            y += 22
            y = kit.kv(surface, body.left, y, body.width, "SUN ALT", f"{sun.alt:+.0f} DEG", color, size="s")
        # moon
        mf = self.moon_f
        draw_moon(surface, (body.left + 14, y + 18), 12, mf, color)
        kit.text(surface, moon_phase_name(mf), (body.left + 34, y + 4), kit.INK, "s")
        kit.text(surface, f"{abs(mf) * 100:.0f}% LIT", (body.left + 34, y + 20), kit.dim(color), "s")
        y += 42
        for ts, label in self.events[:3]:
            y = kit.kv(surface, body.left, y, body.width, label, datetime.fromtimestamp(ts).strftime("%H:%M"), color, size="s")
        y += 4
        kit.rule(surface, body.left, body.right, y, kit.faint(color))
        y += 6
        kit.text(surface, "PLANETS" + ("" if self.live else f" AT {NIGHT_HOUR:02d}:00"), (body.left, y), kit.dim(color), "xs")
        y += 14
        for name in ephem.PLANETS:
            b = self.bodies.get(name)
            if not b:
                continue
            up = b.alt > 0
            val = f"{b.alt:+3.0f} {_card(b.az):>2}" if up else "BELOW"
            y = kit.kv(surface, body.left, y, body.width, name, val, color, kit.AMBER if up else kit.faint(color), "s")

        # callout card for the current target
        if tgt and body.bottom - y > 54:
            name, mag, x, y0, alt = tgt
            card = pygame.Rect(body.left, body.bottom - 50, body.width, 50)
            kit.brackets(surface, card, kit.AMBER, 6, 1)
            kit.text(surface, kit.typed(name, (t - 1.6) % DWELL, 0.0), (card.left + 6, card.top + 4), kit.AMBER, "m")
            info = PLANET_INFO.get(name, f"STAR // MAG {round(mag, 1) + 0.0:+.1f}")
            kit.text(surface, info, (card.left + 6, card.top + 24), kit.dim(color), "xs")
            kit.text(surface, f"ALT {alt:.0f}", (card.right - 6, card.top + 6), color, "s", "topright")

        n_vis = len([1 for _, mg, *_ in self.targets])
        n_up = sum(1 for p in ephem.PLANETS if self.bodies.get(p) and self.bodies[p].alt > 0)
        when = "UP" if self.live else f"AT {NIGHT_HOUR:02d}:00"
        app.status_line = f"{ephem.twilight(sun.alt) if sun else ''} // MOON {abs(mf) * 100:.0f}%" \
                          f" // {n_up} PLANET{'S' if n_up != 1 else ''} {when}"


def _card(az: float) -> str:
    return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][int((az + 22.5) % 360 // 45)]
