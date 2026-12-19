"""ORBITAL screen: the International Space Station over a wireframe Earth.

Globe (left): ISS at altitude with past/future ground track, its visibility
footprint, the day/night terminator and home. Panel (right): live telemetry
and the next pass over home. While the ISS is above the horizon at home the
module reports an ``overhead`` state so the priority rules can show it.
"""

from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Optional

import numpy as np
import pygame

from sentinel.core import ScreenModule
from sentinel.ui import kit

from .tracker import MIN_ELEV, OrbitalTracker, compass

try:
    from sentinel.gl.gfx import look_at, perspective
    from sentinel.gl.globe import Globe, LineBatch, camera_distance, facing_rotation, project, xyz, xyz_array
except Exception:  # pragma: no cover - SDL-only installs
    Globe = None

CACHE_DIR = Path(__file__).resolve().parents[3] / ".cache-gl"
ALT_SCALE = 2.2  # orbit altitude exaggeration so it reads as "above" the surface


def _fmt_dt(seconds: float) -> str:
    s = max(0, int(seconds))
    h, m, sec = s // 3600, s % 3600 // 60, s % 60
    return f"{h:02d}:{m:02d}:{sec:02d}"


class OrbitalModule(ScreenModule):
    slug = "orbital"

    def __init__(self, config: Optional[dict] = None) -> None:
        super().__init__(config=config)
        self.tracker: Optional[OrbitalTracker] = None
        self.globe = None
        self.view_lat, self.view_lon = 0.0, 0.0
        self.mvp = np.eye(4, dtype=np.float32)
        self.model = np.eye(4, dtype=np.float32)
        self._state = None
        self._track = None
        self._track_t = 0.0
        self._overhead = False

    # ------------------------------------------------------------ lifecycle
    def _home(self):
        cfg = self.config or {}
        lat, lon = cfg.get("latitude"), cfg.get("longitude")
        if lat is None or lon is None:
            # fall back to the radar's home position so coordinates live in one place
            radar = getattr(self.manager, "modules", {}).get("radar") if self.manager else None
            rcfg = getattr(radar, "config", {}) or {}
            lat, lon = rcfg.get("map_latitude", 0.0), rcfg.get("map_longitude", 0.0)
        return float(lat), float(lon)

    def on_load(self) -> None:
        lat, lon = self._home()
        self.tracker = OrbitalTracker(lat, lon, CACHE_DIR)
        self.tracker.start(interval_hours=float((self.config or {}).get("refresh_hours", 6)))
        self.view_lat, self.view_lon = lat, lon

    def on_unload(self) -> None:
        if self.tracker:
            self.tracker.stop()

    def on_show(self) -> None:
        if self.app:
            self.app.header_title_text = "S.E.N.T.I.N.E.L. // ORBITAL"

    # ------------------------------------------------------------ update
    def update(self, dt: float) -> None:
        if not self.tracker:
            return
        now = time.time()
        st = self.tracker.state(now)
        self._state = st
        if st is not None:
            overhead = st.el >= MIN_ELEV
            if overhead:
                self.report_state("overhead", metadata={"elevation": round(st.el, 1)}, expires_in=30.0)
            elif self._overhead:
                self.report_state(None)
            self._overhead = overhead
        if not self.active or st is None:
            return
        if now - self._track_t > 10 or self._track is None:
            self._track = self.tracker.ground_track(now)
            self._track_t = now
        # camera: halfway between the ISS and home, so both are usually in view
        hl, ho = self.tracker.home
        dlon = (st.lon - ho + 540) % 360 - 180
        target_lat = max(-55.0, min(55.0, (st.lat + hl) / 2))
        target_lon = ho + dlon / 2 if abs(dlon) < 100 else st.lon
        k = 1 - math.exp(-dt * 0.8)
        self.view_lon += ((target_lon - self.view_lon + 540) % 360 - 180) * k
        self.view_lat += (target_lat - self.view_lat) * k

    # ------------------------------------------------------------ layout
    def _rects(self):
        cr = self.app.content_rect
        panel = pygame.Rect(cr.right - 212, cr.top, 212, cr.height)
        globe = pygame.Rect(cr.left, cr.top, cr.width - 220, cr.height)
        return globe, panel

    # ------------------------------------------------------------ 3D
    def render_gl(self, gl) -> bool:  # pragma: no cover - OpenGL rendering
        if Globe is None or self.app is None or self._state is None:
            return False
        color = self.app.current_theme_color
        if self.globe is None:
            self.globe = Globe(gl.ctx, color)
        st = self._state
        rect, _ = self._rects()
        out_size = self.app.screen.get_size()
        c = [v / 255 for v in color]
        amber = [v / 255 for v in kit.AMBER]
        ink = [v / 255 for v in kit.INK]
        b = LineBatch()

        r_iss = 1 + st.alt_km / 6371.0 * ALT_SCALE
        if self._track is not None:
            times, lat, lon, alt = self._track
            pts = xyz_array(lat, lon, 1.0) * (1 + alt / 6371.0 * ALT_SCALE)[:, None]
            past = times <= st.t
            ip = int(past.sum())
            if ip > 1:
                b.polyline(pts[:ip], [v * 0.4 for v in amber])
            fut = pts[max(ip - 1, 0):]
            if len(fut) > 1:
                seg = np.stack([fut[:-1], fut[1:]], 1)[::2].reshape(-1, 3)  # dashed future orbit
                b._add(seg, amber)
            # ground projection of the coming orbit, faint
            ground = xyz_array(lat[ip:], lon[ip:], 1.004)
            if len(ground) > 1:
                b.polyline(ground, [v * 0.3 for v in c])

        iss = np.array(xyz(st.lat, st.lon, r_iss))
        sub = np.array(xyz(st.lat, st.lon, 1.004))
        b.seg(tuple(sub), tuple(iss), ink)
        s = 0.035
        for axis in ((s, 0, 0), (0, s, 0), (0, 0, s)):
            b.seg(tuple(iss - axis), tuple(iss + axis), ink)
        b.surface_circle(st.lat, st.lon, st.footprint_deg, [v * (0.6 + 0.4 * st.sunlit) for v in amber], n=64)
        # day/night terminator: great circle 90 deg from the subsolar point
        b.surface_circle(*st.subsolar, 90.0, [v * 0.45 for v in c], n=128)
        hl, ho = self.tracker.home
        b.surface_circle(hl, ho, 1.2, ink, n=12)
        if st.el > 0:
            b.seg(xyz(hl, ho, 1.004), tuple(iss), ink)

        self.model = facing_rotation(self.view_lat, self.view_lon)
        dist = camera_distance(min(rect.width, rect.height) * 0.43, out_size[1], 36)
        eye = np.array([0.0, 0.0, dist], np.float32)
        proj = perspective(36, out_size[0] / out_size[1], 0.3, 50)
        shift = np.eye(4, dtype=np.float32)
        shift[0, 3] = rect.centerx / out_size[0] * 2 - 1
        shift[1, 3] = 1 - rect.centery / out_size[1] * 2
        self.mvp = shift @ proj @ look_at(eye, (0, 0, 0))
        gl.begin_scene(hi=True, line_width=2.0, clip=rect)
        self.globe.render(self.mvp, self.model, eye, b, tint=color)
        return True

    def _screen(self, lat, lon, r=1.0):
        p = self.model @ np.array([*xyz(lat, lon, r), 1.0], np.float32)
        return project(self.mvp, p[:3], self.app.screen.get_size())

    # ------------------------------------------------------------ HUD
    def render(self, surface: pygame.Surface) -> None:  # pragma: no cover - Pygame rendering
        app = self.app
        if not app or not self.tracker:
            return
        color = app.current_theme_color
        t = app.section_time
        globe, panel = self._rects()
        st = self._state
        body = kit.panel(surface, panel, "ISS // ZARYA", color, t, code="NORAD 25544")
        if st is None:
            kit.text(surface, kit.typed("ACQUIRING ORBITAL ELEMENTS...", t, 0.3), globe.center, color, "m", "center")
            app.status_line = "WAITING FOR CELESTRAK TLE"
            return

        # labels on the globe
        hl, ho = self.tracker.home
        hp = self._screen(hl, ho, 1.0)
        if hp and globe.collidepoint(hp):
            kit.text(surface, "HOME", (hp[0] + 8, hp[1] - 6), kit.INK, "xs")
        ip = self._screen(st.lat, st.lon, 1 + st.alt_km / 6371.0 * ALT_SCALE)
        if ip and globe.collidepoint(ip):
            tag = (ip[0] + 14, ip[1] - 28)
            pygame.draw.line(surface, kit.INK, (ip[0] + 4, ip[1] - 4), (tag[0] - 2, tag[1] + 16), 1)
            kit.text(surface, "ISS", tag, kit.INK, "m")
            kit.text(surface, "SUNLIT" if st.sunlit else "ECLIPSE", (tag[0], tag[1] + 18), kit.AMBER if st.sunlit else kit.dim(color), "xs")

        # telemetry
        y = body.top
        rows = [("ALTITUDE", f"{st.alt_km:.0f} KM"),
                ("VELOCITY", f"{st.speed_kms:.2f} KM/S"),
                ("LATITUDE", f"{abs(st.lat):05.2f} {'N' if st.lat >= 0 else 'S'}"),
                ("LONGITUDE", f"{abs(st.lon):06.2f} {'E' if st.lon >= 0 else 'W'}"),
                ("RANGE", f"{st.rng_km:,.0f} KM".replace(",", " "))]
        if self.tracker.crew:
            rows.append(("CREW", f"{self.tracker.crew} ABOARD"))
        for i, (k, v) in enumerate(rows):
            if kit.ease(t, 0.3 + i * 0.07, 0.2) <= 0:
                break
            y = kit.kv(surface, body.left, y, body.width, k, v, color, size="m")
        y += 8

        passes = self.tracker.upcoming_passes()
        now = time.time()
        if st.el >= 0:
            kit.text(surface, "OVERHEAD NOW" if kit.blink(t, 1.2) else "", (body.left, y), kit.AMBER, "l")
            y += 30
            y = kit.kv(surface, body.left, y, body.width, "ELEVATION", f"{st.el:.0f} DEG", color, kit.AMBER, "m")
            y = kit.kv(surface, body.left, y, body.width, "LOOK", f"{st.az:03.0f} {compass(st.az)}", color, kit.AMBER, "m")
            app.status_line = f"ISS ABOVE HOME // EL {st.el:.0f} AZ {st.az:03.0f} {compass(st.az)}"
        elif passes:
            p = passes[0]
            kit.text(surface, "NEXT PASS OVER HOME", (body.left, y), kit.dim(color), "xs")
            kit.text(surface, "T-" + _fmt_dt(p.aos - now), (body.left, y + 12), kit.AMBER, "l")
            y += 46
            y = kit.kv(surface, body.left, y, body.width, "RISES", time.strftime("%a %H:%M", time.localtime(p.aos)).upper(), color, size="m")
            y = kit.kv(surface, body.left, y, body.width, "MAX ELEV", f"{p.max_el:.0f} DEG", color, size="m")
            y = kit.kv(surface, body.left, y, body.width, "PATH", f"{compass(p.az_aos)} > {compass(p.az_los)}", color, size="m")
            vis = "NAKED EYE" if p.visible else "NOT VISIBLE"
            kit.text(surface, vis, (body.left, y + 2), kit.AMBER if p.visible else kit.faint(color), "s")
            # how many passes in the window, as a strip of ticks sized by elevation
            strip = pygame.Rect(body.left, max(y + 40, body.bottom - 62), body.width, 0)
            strip.height = body.bottom - 16 - strip.top
            span = 36 * 3600
            kit.text(surface, "PASSES NEXT 36 H", (body.left, strip.top - 16), kit.dim(color), "xs")
            kit.text(surface, "MAX ELEV", (body.right, strip.top - 16), kit.faint(color), "xs", "topright")
            for hh in range(0, 37, 6):  # time scale: a tick every 6 h
                x = strip.left + int(hh / 36 * (strip.width - 3))
                pygame.draw.line(surface, kit.faint(color), (x, strip.bottom), (x, strip.bottom + 3), 1)
                lab = "NOW" if hh == 0 else f"+{hh}H"
                if hh % 12 == 0:
                    anchor = "topleft" if hh == 0 else ("topright" if hh == 36 else "midtop")
                    kit.text(surface, lab, (x, strip.bottom + 3), kit.dim(color), "xs", anchor)
            for q in passes:
                x = strip.left + int((q.aos - now) / span * (strip.width - 3))
                if strip.left <= x < strip.right:
                    h = max(3, int(q.max_el / 90 * strip.height))
                    surface.fill(kit.AMBER if q.visible else color, (x, strip.bottom - h, 3, h))
            pygame.draw.line(surface, kit.dim(color), strip.bottomleft, strip.bottomright, 1)
            app.status_line = f"ISS {compass(st.az)} OF HOME {st.rng_km:,.0f} KM // NEXT PASS {time.strftime('%H:%M', time.localtime(p.aos))}".replace(",", " ")
