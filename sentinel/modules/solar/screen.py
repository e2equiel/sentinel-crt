"""SPACE WEATHER screen: the Sun, the solar wind and Earth, driven by NOAA SWPC data.

Scene (left): a large wireframe Sun with a flickering corona and an active
region that pulses with the current X-ray class; every few seconds an
eruption leaves it and travels at the measured wind speed until it strikes
the bow shock. Earth sits inside its magnetosphere (field lines squeezed on
the day side, swept into a tail behind) with aurora ovals sized by Kp. The
view is rolled so the Sun-Earth line runs up the diagonal. Panel (right):
NOAA R/S/G scales, Kp for the last three days, X-ray flare class and wind.
"""

from __future__ import annotations

import math
import random
import time
from typing import Optional

import numpy as np
import pygame

from sentinel.core import ScreenModule
from sentinel.ui import kit

from .tracker import SpaceWeatherTracker, flare_class

try:
    from sentinel.gl.gfx import look_at, perspective
    from sentinel.gl.globe import Globe, LineBatch, rot_y
except Exception:  # pragma: no cover - SDL-only installs
    Globe = None

EARTH_X = 3.9
EARTH_R = 0.2
ROLL = math.radians(30)
MS0 = 0.62          # magnetopause standoff at nominal wind pressure (world units, not to scale)
CME_PERIOD = 11.0   # seconds between eruptions at 400 km/s
AU_KM = 149.6e6
FLARE_LEVEL = {"A": 0.3, "B": 0.45, "C": 0.65, "M": 0.85, "X": 1.0}
SCALE_TEXT = {"R": "RADIO BLACKOUT", "S": "RADIATION STORM", "G": "GEOMAG STORM"}


def _kp_label(kp: float) -> str:
    if kp >= 5:
        return f"STORM G{min(5, int(kp) - 4)}"
    return "ACTIVE" if kp >= 4 else "UNSETTLED" if kp >= 3 else "QUIET"


class SpaceWeatherModule(ScreenModule):
    slug = "space_weather"

    def __init__(self, config: Optional[dict] = None) -> None:
        super().__init__(config=config)
        self.tracker: Optional[SpaceWeatherTracker] = None
        self.globe = None
        self.mvp = np.eye(4, dtype=np.float32)
        self.yaw = 0.0
        rng = random.Random(7)
        # solar-wind streamlines: start height/depth offsets and phase
        self.streams = [(rng.uniform(-1.4, 1.4), rng.uniform(-1.4, 1.4), rng.random()) for _ in range(40)]
        self.loops = [(rng.uniform(-35, 35), rng.uniform(0, 360), rng.uniform(6, 14)) for _ in range(6)]
        self._data = None
        self._storm = False

    def on_load(self) -> None:
        self.tracker = SpaceWeatherTracker()
        self.tracker.start(float((self.config or {}).get("refresh_seconds", 300)))

    def on_unload(self) -> None:
        if self.tracker:
            self.tracker.stop()

    def on_show(self) -> None:
        if self.app:
            self.app.header_title_text = "S.E.N.T.I.N.E.L. // SPACE WEATHER"

    def update(self, dt: float) -> None:
        if not self.tracker:
            return
        d = self.tracker.snapshot()
        self._data = d
        kp = d["kp"][-1][1] if d["kp"] else 0.0
        storm = kp >= 6 or int(d["scales"].get("G", "0") or 0) >= 2
        if storm:
            self.report_state("storm", metadata={"kp": kp}, expires_in=900.0)
        elif self._storm:
            self.report_state(None)
        self._storm = storm
        if self.active:
            self.yaw = -0.3 + 0.12 * math.sin(time.monotonic() * 0.05)  # gentle sway, keeps both bodies framed

    def _rects(self):
        cr = self.app.content_rect
        return pygame.Rect(cr.left, cr.top, cr.width - 220, cr.height), pygame.Rect(cr.right - 212, cr.top, 212, cr.height)

    # ------------------------------------------------------------ geometry
    def _corona(self):
        """Radial streamers: random directions, longer near the solar equator."""
        rng = np.random.default_rng(11)
        d = rng.normal(size=(150, 3))
        d /= np.linalg.norm(d, axis=1, keepdims=True)
        ln = 0.18 + rng.random(150) * 1.15 * (1.0 - np.abs(d[:, 1]) * 0.75) ** 2
        return d.astype(np.float32), ln.astype(np.float32), (rng.random(150) * 6.3).astype(np.float32)

    def _magnetosphere(self, ms: float):
        """Field lines in one meridian plane (x sunward-negative, y up), as 2D segment pairs."""
        segs, tail = [], []
        lat = np.linspace(-1.0, 1.0, 19)
        for k in (0.36, 0.52, 0.7, 0.88):
            lw = ms * k
            if lw < EARTH_R * 1.25:
                continue
            l0 = math.acos(math.sqrt(EARTH_R / lw))
            la = lat * l0
            r = lw * np.cos(la) ** 2
            for side in (-1.0, 1.0):  # sunward side compressed, night side stretched
                stretch = 1.0 if side < 0 else 1.0 + 1.6 * k ** 2
                pts = np.stack([side * r * np.cos(la) * stretch, r * np.sin(la)], 1)
                segs.append(np.stack([pts[:-1], pts[1:]], 1))
        s = np.linspace(0, 1, 10)[:, None]
        for h in (0.42, 0.62, 0.82, 1.0):  # open lines swept back into the magnetotail
            for sy in (1.0, -1.0):
                p0 = np.array([-EARTH_R * 0.3, sy * EARTH_R * 0.95])
                p1 = np.array([-ms * 0.45, sy * ms * h * 1.15])
                p2 = np.array([ms * 0.7, sy * ms * h])
                bez = (1 - s) ** 2 * p0 + 2 * (1 - s) * s * p1 + s ** 2 * p2
                bez = np.vstack([bez, [ms * 4.5, sy * ms * h * 1.12]])
                tail.append(np.stack([bez[:-1], bez[1:]], 1))
        y = np.linspace(-1.9, 1.9, 15) * ms  # magnetopause outline
        mp = np.stack([-ms + y ** 2 / (2.4 * ms), y], 1)
        shock = ms * 1.4  # bow shock: a paraboloid outline in two planes, sunward of Earth
        off = np.linspace(-1.0, 1.0, 25) * shock * 1.9
        xs = EARTH_X - shock + off ** 2 / (2 * shock)
        zero = np.zeros_like(off)
        bow = []
        for pts in (np.stack([xs, off, zero], 1), np.stack([xs, zero, off], 1)):
            bow.append(np.stack([pts[:-1], pts[1:]], 1).reshape(-1, 3))
        return (np.concatenate(segs).astype(np.float32), np.concatenate(tail).astype(np.float32),
                np.stack([mp[:-1], mp[1:]], 1).astype(np.float32), np.concatenate(bow).astype(np.float32))

    @staticmethod
    def _spin_planes(seg2d: np.ndarray, phis, x0: float) -> np.ndarray:
        """Rotate 2D meridian segments about the Sun-Earth (x) axis into 3D, flattened to vertices."""
        flat = seg2d.reshape(-1, 2)
        n = len(flat)
        v = np.empty((len(phis), n, 3), np.float32)
        v[:, :, 0] = flat[:, 0] + x0
        ph = np.asarray(phis, np.float32)[:, None]
        v[:, :, 1] = flat[:, 1] * np.cos(ph)
        v[:, :, 2] = flat[:, 1] * np.sin(ph)
        return v.reshape(-1, 3)

    def _build_static(self):
        """Geometry that never changes, built once so each frame only transforms arrays."""
        def pairs(pts):
            return np.stack([pts[:-1], pts[1:]], 1).reshape(-1, 3)

        a = np.linspace(0, 2 * np.pi, 37)
        rings = [pairs(np.stack([np.cos(a) * math.cos(la), np.full_like(a, math.sin(la)), np.sin(a) * math.cos(la)], 1))
                 for la in np.radians(np.arange(-60, 61, 30))]
        self._rings = np.concatenate(rings).astype(np.float32)
        # sun body (spins about y): meridians, then coronal loops; per-vertex loop index and longitude
        body, idx, lons = [], [], []
        la = np.linspace(-np.pi / 2, np.pi / 2, 13)
        for i in range(8):
            lo = i * np.pi / 4
            v = pairs(np.stack([np.cos(la) * math.cos(lo), np.sin(la), np.cos(la) * math.sin(lo)], 1))
            body.append(v); idx.append(np.full(len(v), -1)); lons.append(np.zeros(len(v)))
        sv = np.linspace(0, math.pi, 17)[:, None]
        for j, (lat, lon, h) in enumerate(self.loops):
            lo, la_ = math.radians(lon), math.radians(lat)
            base = np.array([math.cos(la_) * math.cos(lo), math.sin(la_), math.cos(la_) * math.sin(lo)])
            side = np.array([-base[2], 0.0, base[0]])
            side /= np.linalg.norm(side) + 1e-9
            v = pairs(base * (1 + math.radians(h) * 3.2 * np.sin(sv)) + side * np.cos(sv) * 0.16)
            body.append(v); idx.append(np.full(len(v), j)); lons.append(np.full(len(v), lon))
        self._body = np.concatenate(body).astype(np.float32)
        self._body_loop = np.concatenate(idx)
        self._body_lon = np.concatenate(lons).astype(np.float32)
        # limb glow: unit circle (cos, sin, radius) and brightness per vertex
        ca = np.linspace(0, 2 * np.pi, 49)
        circ = np.stack([np.cos(ca), np.sin(ca)], 1)
        self._circ = circ.astype(np.float32)
        cp = np.stack([circ[:-1], circ[1:]], 1).reshape(-1, 2)
        gl_, gk = [], []
        for r, k in ((1.0, 1.0), (1.06, 0.55), (1.16, 0.25)):
            gl_.append(np.c_[cp, np.full(len(cp), r)]); gk.append(np.full(len(cp), k))
        self._glow_unit = np.concatenate(gl_).astype(np.float32)
        self._glow_k = np.concatenate(gk).astype(np.float32)
        self._cor = self._corona()
        # active region rings facing Earth (+x), on the surface at latitude 12
        c0 = np.array([math.cos(math.radians(12)), math.sin(math.radians(12)), 0.0])
        e1 = np.array([0.0, 0.0, 1.0])
        e2 = np.cross(c0, e1)
        t20 = np.linspace(0, 2 * np.pi, 21)
        ar, ak = [], []
        for rr in (3.0, 6.0, 9.5):
            ang = math.radians(rr)
            pts = (c0 * math.cos(ang) + (np.cos(t20)[:, None] * e1 + np.sin(t20)[:, None] * e2) * math.sin(ang)) * 1.01
            v = pairs(pts); ar.append(v); ak.append(np.full(len(v), 1 - rr / 14))
        self._ar = np.concatenate(ar).astype(np.float32)
        self._ar_k = np.concatenate(ak).astype(np.float32)
        # eruption shell at unit radius: three cone rings around +x
        cm, ck = [], []
        for ang in (9.0, 18.0, 27.0):
            aa = math.radians(ang)
            pts = np.stack([np.full(len(circ), math.cos(aa)), math.sin(aa) * circ[:, 0], math.sin(aa) * circ[:, 1]], 1)
            v = pairs(pts); cm.append(v); ck.append(np.full(len(v), 1.0 - ang / 40.0))
        self._cme = np.concatenate(cm).astype(np.float32)
        self._cme_k = np.concatenate(ck).astype(np.float32)
        # aurora rings: (cos, sin, lift, hemisphere, brightness) per vertex
        c25 = circ[::2]
        c25p = np.stack([c25[:-1], c25[1:]], 1).reshape(-1, 2)
        au = []
        for hemi in (1.0, -1.0):
            for lift, kk in ((1.05, 1.0), (1.15, 0.45)):
                au.append(np.c_[c25p, np.full(len(c25p), lift), np.full(len(c25p), hemi), np.full(len(c25p), kk)])
        self._aur_unit = np.concatenate(au).astype(np.float32)
        dm = 0.07
        dia = np.array([[0, dm, 0], [dm, 0, 0], [0, -dm, 0], [-dm, 0, 0], [0, dm, 0]], np.float32)
        self._diamond = pairs(dia).astype(np.float32)
        st = np.array(self.streams)
        self._st = np.repeat(st, 3, 0)
        self._st[:, 2] += np.tile(np.arange(3) / 3, len(st))

    @staticmethod
    def _verts(b, pts, col_a, col_b=None):
        """Append segment vertices; with col_b the colour fades from the first to the second vertex."""
        n = len(pts)
        c = np.empty((n, 7), np.float32)
        c[:, :3] = pts
        if col_b is None:
            c[:, 3:6] = col_a
        else:
            c[0::2, 3:6], c[1::2, 3:6] = col_a, col_b
        c[:, 6] = 1.0
        b.chunks.append(c)
        b.count += n

    # ------------------------------------------------------------ 3D
    def render_gl(self, gl) -> bool:  # pragma: no cover - OpenGL rendering
        if Globe is None or self.app is None or self._data is None:
            return False
        color = self.app.current_theme_color
        if self.globe is None:
            self.globe = Globe(gl.ctx, color)
        rect, _ = self._rects()
        out = self.app.screen.get_size()
        t = time.monotonic()
        amber = np.array([v / 255 for v in kit.AMBER], np.float32)
        c = np.array([v / 255 for v in color], np.float32)
        ink = np.array([v / 255 for v in kit.INK], np.float32)
        d = self._data
        b = LineBatch()

        wind = d["wind"]
        speed = float(wind.get("proton_speed") or 400.0)
        density = float(wind.get("proton_density") or 5.0)
        kp = d["kp"][-1][1] if d["kp"] else 1.0
        flux = d["xray"][-1] if d["xray"] else None
        level = FLARE_LEVEL.get(flare_class(flux)[:1], 0.3)
        # magnetopause standoff shrinks with ram pressure ~ (n v^2)^(-1/6); the bow shock sits outside it
        pf = (max(density, 0.5) * speed ** 2 / (5 * 400 ** 2)) ** (-1 / 6)
        ms = MS0 * min(max(pf, 0.6), 1.4)
        shock = ms * 1.4
        if getattr(self, "_ms_key", None) != round(ms, 3):
            self._ms_key = round(ms, 3)
            self._mag = self._magnetosphere(ms)

        target = np.array([1.8, 0.15, 0.0], np.float32)
        dist = 9.0
        eye = target + np.array([math.sin(self.yaw) * dist, 2.6, math.cos(self.yaw) * dist], np.float32)

        # --- the Sun: latitude rings, rotating meridians and loops, a glow of rings around the limb
        if not hasattr(self, "_rings"):
            self._build_static()
        spin = t * 0.12
        self._verts(b, self._rings, amber * 0.7)
        cs, sn = math.cos(spin), math.sin(spin)
        body = self._body
        rot = np.empty_like(body)
        rot[:, 0] = body[:, 0] * cs - body[:, 2] * sn
        rot[:, 1] = body[:, 1]
        rot[:, 2] = body[:, 0] * sn + body[:, 2] * cs
        k = np.where(self._body_loop < 0, 0.45, 0.6 + 0.4 * np.sin(t * 2 + self._body_lon))
        self._verts(b, rot, k[:, None] * amber)
        ex, ey, ez = float(eye[0]), float(eye[1]), float(eye[2])
        n = math.sqrt(ex * ex + ey * ey + ez * ez)
        vx, vy, vz = ex / n, ey / n, ez / n
        un = math.hypot(vz, vx)  # u = view x up, w = u x view (written out: np.cross is slow on the Pi)
        ux, uz = -vz / un, vx / un
        wx, wy, wz = -uz * vy, uz * vx - ux * vz, ux * vy
        glow = self._glow_unit[:, :1] * np.array([ux, 0.0, uz], np.float32) + self._glow_unit[:, 1:2] * np.array([wx, wy, wz], np.float32)
        glow = glow * self._glow_unit[:, 2:3] + np.array([vx, vy, vz], np.float32) * 0.05
        self._verts(b, glow, self._glow_k[:, None] * amber)

        # corona: streamers flickering around the limb, bright at the base, fading outward
        dirs, ln, ph = self._cor
        L = ln * (0.75 + 0.25 * np.sin(t * 0.7 + ph)) * (0.8 + 0.4 * level)
        seg = np.empty((len(dirs) * 2, 3), np.float32)
        seg[0::2] = dirs * 1.03
        seg[1::2] = dirs * (1.03 + L)[:, None]
        self._verts(b, seg, amber, amber * 0.08)

        # active region facing Earth: pulses brighter with the current X-ray flare class
        pulse = 0.5 + 0.5 * math.sin(t * 3.0)
        self._verts(b, self._ar, (self._ar_k * (0.4 + 0.6 * level * (0.7 + 0.3 * pulse)))[:, None] * amber)

        # --- eruption: a shell launched from the active region, travelling at the measured wind speed
        period = CME_PERIOD * min(max(400.0 / speed, 0.5), 1.6)
        phase = (t % period) / period
        x_hit = EARTH_X - shock
        front = 1.05 + phase / 0.8 * (x_hit - 1.05)
        if phase < 0.8:
            fade = 1.0 - 0.6 * phase
            self._verts(b, self._cme * front + np.array([0.0, 0.2, 0.0], np.float32),
                        (self._cme_k * fade)[:, None] * ink)
        hit = max(0.0, 1.0 - (phase - 0.8) / 0.15) if phase >= 0.8 else 0.0

        # --- solar wind: dashes flowing sun -> earth, bent around the bow shock (vectorized)
        flow = speed / 400.0 * 0.2
        y0, z0, ph0 = self._st[:, 0], self._st[:, 1], self._st[:, 2]
        uu = (ph0 + t * flow) % 1.0
        x = 1.3 + uu * (EARTH_X + 2.0 - 1.3)
        sc = 0.45 + 0.4 * uu
        y, z = y0 * sc, z0 * sc
        dx = x - x_hit
        r = np.maximum(np.hypot(y, z), 1e-3)
        lim = shock * 1.05 + np.maximum(dx, 0) * 0.85
        push = np.where((dx > -0.1) & (r < lim), lim / r, 1.0)
        seg = np.empty((len(x) * 2, 3), np.float32)
        seg[0::2, 0], seg[0::2, 1], seg[0::2, 2] = x, y * push, z * push
        seg[1::2] = seg[0::2]
        seg[1::2, 0] += 0.2
        k = np.repeat(0.25 + 0.45 * np.sin(uu * np.pi), 2)
        self._verts(b, seg, k[:, None] * c)

        # --- bow shock (flashes when the eruption arrives) and the magnetosphere
        closed, tail, mp, bow = self._mag
        self._verts(b, bow, ink * (0.45 + 0.55 * hit))
        phis = [spin * 0.6 + i * math.pi / 3 for i in range(3)]
        squeeze = 1.0 - 0.08 * hit
        self._verts(b, self._spin_planes(closed * squeeze, phis, EARTH_X), c * (0.6 + 0.4 * hit))
        self._verts(b, self._spin_planes(tail * squeeze, phis[:2], EARTH_X), c * 0.32)
        self._verts(b, self._spin_planes(mp * squeeze, (0.0, math.pi / 2), EARTH_X), c * 0.25)

        # aurora ovals: move toward the equator and brighten as Kp rises
        alat = math.radians(max(55.0, 71.0 - 1.6 * kp))
        aur = kit.AMBER if kp >= 5 else color
        ac = np.array([v / 255 for v in aur], np.float32)
        ring = self._aur_unit  # columns: cos, sin, lift, hemisphere, brightness
        rr = EARTH_R * ring[:, 2] * math.cos(alat)
        pts = np.empty((len(ring), 3), np.float32)
        pts[:, 0] = EARTH_X + rr * ring[:, 0]
        pts[:, 1] = ring[:, 3] * EARTH_R * ring[:, 2] * math.sin(alat)
        pts[:, 2] = rr * ring[:, 1]
        fl = 0.55 + 0.45 * np.sin(t * 4.0 + ring[:, 2] * 9 + ring[:, 3])
        self._verts(b, pts, (ring[:, 4] * fl * min(1.0, 0.4 + kp / 6))[:, None] * ac)

        # L1: where DSCOVR samples the wind before it reaches Earth
        l1 = np.array([x_hit - 0.45, 0.0, 0.0], np.float32)
        self._verts(b, self._diamond + l1, ink * 0.9)

        proj = perspective(38, out[0] / out[1], 0.3, 80)
        shift = np.eye(4, dtype=np.float32)
        shift[0, 3] = rect.centerx / out[0] * 2 - 1
        shift[1, 3] = 1 - rect.centery / out[1] * 2
        # roll the view so the Sun-Earth line runs up the diagonal of the narrow scene area
        roll = np.eye(4, dtype=np.float32)
        ca, sa = math.cos(ROLL), math.sin(ROLL)
        roll[0, 0], roll[0, 1], roll[1, 0], roll[1, 1] = ca, -sa, sa, ca
        self.mvp = shift @ proj @ roll @ look_at(eye, target)
        gl.begin_scene(hi=True, line_width=2.0, clip=rect)
        self.globe.render(self.mvp, np.eye(4, dtype=np.float32), eye, b, draw_globe=False)
        m = np.eye(4, dtype=np.float32)
        m[:3, :3] *= EARTH_R
        m[0, 3] = EARTH_X
        self.globe.render(self.mvp, m @ rot_y(t * 0.2), eye, None, tint=color)
        self._geo = {"shock": shock, "ms": ms, "l1": l1, "front": front if phase < 0.8 else None, "hit": hit}
        return True

    def _proj(self, p):
        v = self.mvp @ np.array([*p, 1.0], np.float32)
        if v[3] <= 0:
            return None
        size = self.app.screen.get_size()
        return int((v[0] / v[3] * 0.5 + 0.5) * size[0]), int((0.5 - v[1] / v[3] * 0.5) * size[1])

    # ------------------------------------------------------------ HUD
    def render(self, surface: pygame.Surface) -> None:  # pragma: no cover - Pygame rendering
        app = self.app
        if not app or self._data is None:
            return
        d = self._data
        color = app.current_theme_color
        t = app.section_time
        scene, panel = self._rects()

        geo = getattr(self, "_geo", None)
        if geo:
            wind = d["wind"]
            speed = float(wind.get("proton_speed") or 0.0)
            cls = flare_class(d["xray"][-1] if d["xray"] else None)
            labels = [("SUN", (1.55, -1.05, 0.0), kit.AMBER, "s"),
                      ("EARTH", (EARTH_X, -EARTH_R - 0.22, 0.0), kit.INK, "xs"),
                      ("BOW SHOCK", (EARTH_X - geo["shock"] * 0.6, geo["shock"] * 1.45, 0.0), kit.dim(color), "xs"),
                      ("L1 // DSCOVR", (float(geo["l1"][0]), -0.22, 0.0), kit.dim(color), "xs"),
                      (f"FLARE {cls}", (1.0, 1.25, 0.0), kit.AMBER if cls[:1] in "MX" else kit.dim(kit.AMBER), "xs")]
            for label, p, col, size in labels:
                sp = self._proj(p)
                if sp and scene.collidepoint(sp):
                    kit.text(surface, label, sp, col, size, "center")
            if geo["hit"] > 0.3:
                sp = self._proj((EARTH_X - geo["shock"], 0.3, 0.0))
                if sp and scene.collidepoint(sp) and kit.blink(time.monotonic(), 3.0):
                    kit.text(surface, "IMPACT", (sp[0], sp[1] - 18), kit.INK, "xs", "center")
            if speed > 0:
                days = AU_KM / speed / 86400
                sp = self._proj((2.0, 1.25, 0.0))
                if sp and scene.collidepoint(sp):
                    kit.text(surface, f"SOLAR WIND {speed:.0f} KM/S", sp, color, "xs", "center")
                    kit.text(surface, f"SUN TO EARTH {days:.1f} DAYS", (sp[0], sp[1] + 13), kit.dim(color), "xs", "center")
        kit.text(surface, "NOT TO SCALE", (scene.left + 4, scene.top + 2), kit.faint(color), "xs")

        body = kit.panel(surface, panel, "SPACE WEATHER", color, t, code="NOAA SWPC")
        if not d["ok"]:
            kit.text(surface, kit.typed("CONTACTING SWPC...", t, 0.3), body.topleft, color, "s")
            return

        # NOAA scales as three boxes
        w = (body.width - 8) // 3
        for i, k in enumerate(("R", "S", "G")):
            v = int(d["scales"].get(k, "0") or 0)
            box = pygame.Rect(body.left + i * (w + 4), body.top, w, 34)
            col = kit.RED if v >= 3 else kit.AMBER if v >= 1 else kit.dim(color)
            pygame.draw.rect(surface, col, box, 2)
            kit.text(surface, f"{k}{v}", (box.centerx, box.top + 2), kit.INK if v else color, "l", "midtop")
        y = body.top + 40

        # Kp bars, last 3 days (3-hour bins)
        kp = d["kp"]
        cur = kp[-1][1] if kp else 0.0
        kit.text(surface, "PLANETARY K-INDEX", (body.left, y), kit.dim(color), "xs")
        r = kit.text(surface, f"KP {cur:.1f}", (body.left, y + 12), kit.AMBER if cur >= 5 else kit.INK, "l")
        kit.text(surface, _kp_label(cur), (body.right, y + 18), kit.AMBER if cur >= 4 else color, "s", "topright")
        chart = pygame.Rect(body.left, y + 44, body.width, 44)
        if kp:
            bw = chart.width / len(kp)
            for i, (_, v) in enumerate(kp):
                h = max(2, int(v / 9 * chart.height))
                col = kit.RED if v >= 7 else kit.AMBER if v >= 5 else color
                surface.fill(col, (chart.left + int(i * bw), chart.bottom - h, max(2, int(bw) - 2), h))
        pygame.draw.line(surface, kit.faint(color), (chart.left, chart.bottom), (chart.right, chart.bottom), 1)
        g5 = chart.bottom - int(5 / 9 * chart.height)
        for x in range(chart.left, chart.right - 18, 6):
            surface.fill(kit.dim(kit.AMBER), (x, g5, 3, 1))
        kit.text(surface, "G1", (chart.right, g5), kit.dim(kit.AMBER), "xs", "midright")
        kit.text(surface, "-3 D", (chart.left, chart.bottom + 2), kit.faint(color), "xs")
        kit.text(surface, "NOW", (chart.right, chart.bottom + 2), kit.faint(color), "xs", "topright")
        y = chart.bottom + 18

        # X-ray flux (log scale) and flare class
        flux = d["xray"]
        cls = flare_class(flux[-1] if flux else None)
        y = kit.kv(surface, body.left, y, body.width, "X-RAY CLASS", cls, color,
                   kit.AMBER if cls[:1] in "MX" else kit.INK, "m")
        # log flux against the flare classes: A B C M X are decades from 1e-8 W/m2
        xr = pygame.Rect(body.left, y + 4, body.width - 14, 54)
        lo, hi = -7.5, -3.5
        ypos = lambda v: xr.bottom - (min(max(v, lo), hi) - lo) / (hi - lo) * xr.height  # noqa: E731
        for dec, letter in zip(range(-7, -3), "BCMX"):
            yy = int(ypos(dec))
            hot = letter in "MX"
            for x in range(xr.left, xr.right, 4):
                surface.fill(kit.dim(kit.AMBER) if hot else kit.faint(color), (x, yy, 1, 1))
            kit.text(surface, letter, (body.right, yy), kit.dim(kit.AMBER) if hot else kit.dim(color), "xs", "midright")
        if len(flux) > 1:
            logs = [math.log10(max(f, 1e-9)) for f in flux]
            pts = [(xr.left + i / (len(logs) - 1) * xr.width, ypos(v)) for i, v in enumerate(logs)]
            pygame.draw.lines(surface, color, False, pts, 1)
        kit.text(surface, "-24 H", (xr.left, xr.bottom + 2), kit.faint(color), "xs")
        kit.text(surface, "NOW", (xr.right, xr.bottom + 2), kit.faint(color), "xs", "topright")
        y = xr.bottom + 20
        wind, mag = d["wind"], d["mag"]
        y = kit.kv(surface, body.left, y, body.width, "WIND SPEED", f"{wind.get('proton_speed', 0):.0f} KM/S", color, size="m")
        y = kit.kv(surface, body.left, y, body.width, "DENSITY", f"{wind.get('proton_density', 0):.1f} P/CM3", color, size="m")
        bz = mag.get("bz_gsm")
        if bz is not None:
            y = kit.kv(surface, body.left, y, body.width, "IMF BZ", f"{bz:+.1f} NT", color,
                       kit.RED if bz < -10 else kit.AMBER if bz < -5 else kit.INK, "m")
        status = "GEOMAGNETIC STORM IN PROGRESS" if cur >= 5 else "GEOMAGNETIC FIELD " + _kp_label(cur)
        app.status_line = f"{status} // FLARE {cls}"
