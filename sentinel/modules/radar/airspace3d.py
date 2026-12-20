"""3D airspace layer for the radar module (OpenGL renderer only).

Terrain contours come from :mod:`sentinel.gl.terrain`; aircraft come from the
same MQTT flight list the 2D radar uses. Between MQTT updates each aircraft is
moved along its track at its ground speed so motion stays smooth.
"""

from __future__ import annotations

import math
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

from sentinel.gl.airspace import Aircraft, AirspaceScene
from sentinel.gl.gfx import look_at, perspective
from sentinel.gl.terrain import M_PER_DEG_LAT, load_dem

CACHE_DIR = Path(__file__).resolve().parents[3] / ".cache-gl"


class _Fix:
    """Last report for one aircraft plus the correction that hides the jump.

    Position is dead-reckoned from the report time. When a new report lands,
    the gap between where the aircraft was drawn and where the new report puts
    it is kept as an offset that decays over ``SMOOTH_S`` seconds.
    """

    __slots__ = ("east", "north", "alt_ft", "track", "gs_kt", "vs_fpm", "t", "trail", "seen",
                 "off_e", "off_n", "off_alt", "t_fix", "draw_track", "drawn")

    def __init__(self):
        self.trail: list = []
        self.seen = 0.0
        self.off_e = self.off_n = self.off_alt = 0.0
        self.t_fix = 0.0
        self.draw_track = None
        self.drawn = None

    def dead_reckon(self, now: float):
        dt = min(max(now - self.t, 0.0), 45.0)
        a = math.radians(self.track)
        v = self.gs_kt * 0.514444
        return (self.east + math.sin(a) * v * dt, self.north + math.cos(a) * v * dt,
                self.alt_ft + self.vs_fpm / 60.0 * min(dt, 20.0))


SMOOTH_S = 2.5
# Framing: the camera aims part of the way from the middle of the scene toward the tracked
# aircraft, and keeps that aircraft this many pixels inside the map area (home needs less).
AIM_BIAS = 0.45
EDGE_SEL_PX = 95
EDGE_OTHER_PX = 30


class Airspace3DView:
    def __init__(self, lat: float, lon: float, radius_m: float, theme: dict):
        self.lat, self.lon = lat, lon
        self.half_m = max(radius_m * 1.35, 8000.0)
        self.theme = theme
        self.status = "LOADING TERRAIN..."
        self._dem = None
        self._scene: Optional[AirspaceScene] = None
        self._fixes: Dict[str, _Fix] = {}
        self._lock = threading.Lock()
        self.mvp = np.eye(4, dtype=np.float32)
        self.yaw = math.radians(200)
        threading.Thread(target=self._load, daemon=True).start()

    # ------------------------------------------------------------------ data
    def _load(self):
        try:
            self._dem = load_dem(self.lat, self.lon, self.half_m, 100.0, CACHE_DIR)
            self.status = "TERRAIN READY"
        except Exception as exc:  # network down on first run, etc.
            self.status = f"TERRAIN OFFLINE ({type(exc).__name__})"

    @property
    def ready(self) -> bool:
        return self._scene is not None

    def update_flights(self, flights: List[dict]):
        now = time.time()
        m_lon = M_PER_DEG_LAT * math.cos(math.radians(self.lat))
        with self._lock:
            live = set()
            for f in flights:
                fid = str(f.get("id") or f.get("callsign"))
                live.add(fid)
                fx = self._fixes.get(fid)
                fresh = fx is None
                if fresh:
                    fx = self._fixes[fid] = _Fix()
                before = fx.drawn
                fx.east = (float(f.get("longitude", self.lon)) - self.lon) * m_lon
                fx.north = (float(f.get("latitude", self.lat)) - self.lat) * M_PER_DEG_LAT
                fx.alt_ft = float(f.get("altitude") or 0)
                fx.track = float(f.get("track") or 0)
                fx.gs_kt = float(f.get("speed") or 0)
                fx.vs_fpm = float(f.get("vertical_speed") or 0)
                ts = float(f.get("timestamp") or now)
                fx.t = ts if now - 30.0 <= ts <= now + 2.0 else now
                fx.seen = now
                if before is not None:
                    e, n, alt = fx.dead_reckon(now)
                    fx.off_e, fx.off_n, fx.off_alt = before[0] - e, before[1] - n, before[2] - alt
                    if math.hypot(fx.off_e, fx.off_n) > 6000:  # bad fix or long gap: jump
                        fx.off_e = fx.off_n = fx.off_alt = 0.0
                    fx.t_fix = now
            for fid in list(self._fixes):
                if fid not in live:
                    del self._fixes[fid]

    def aircraft(self, callsigns: Dict[str, str], dt_frame: float = 0.0) -> List[Tuple[str, Aircraft]]:
        """Smoothed, dead-reckoned aircraft for this frame, keyed by flight id."""
        now = time.time()
        out = []
        with self._lock:
            for fid, fx in self._fixes.items():
                e, n, alt = fx.dead_reckon(now)
                k = math.exp(-(now - fx.t_fix) / (SMOOTH_S / 3.0)) if fx.t_fix else 0.0
                e, n, alt = e + fx.off_e * k, n + fx.off_n * k, alt + fx.off_alt * k
                fx.drawn = (e, n, alt)
                if fx.draw_track is None:
                    fx.draw_track = fx.track
                else:
                    d = (fx.track - fx.draw_track + 540.0) % 360.0 - 180.0
                    fx.draw_track = (fx.draw_track + d * min(1.0, dt_frame * 1.5)) % 360.0
                ac = Aircraft(callsigns.get(fid, fid), e, n, alt, fx.draw_track, fx.gs_kt, fx.vs_fpm)
                ac.trail = fx.trail
                out.append((fid, ac))
        return out

    # ------------------------------------------------------------------ render
    def render_gl(self, gl, flights_by_id, selected_id, view_rect, out_size, dt) -> bool:
        if self._scene is None:
            if self._dem is None:
                return False
            self._scene = AirspaceScene(gl.ctx, self._dem, self.theme)
        scene = self._scene

        callsigns = {k: str(v.get("callsign") or k) for k, v in flights_by_id.items()}
        planes = self.aircraft(callsigns, dt)
        for _fid, ac in planes:
            p = tuple(scene.aircraft_world(ac))
            if not ac.trail or np.hypot(p[0] - ac.trail[-1][0], p[2] - ac.trail[-1][2]) > 400:
                ac.trail.append(p)
                del ac.trail[:-40]
        sel_cs = callsigns.get(selected_id) if selected_id else None
        scene.update_aircraft([ac for _, ac in planes], sel_cs)

        home_y = scene.y_of(scene.home_elev)
        proj = perspective(40, out_size[0] / out_size[1], 300, 300000)
        # Lens shift so the target sits in the middle of the visible map area, not the screen.
        shift = np.eye(4, dtype=np.float32)
        shift[0, 3] = (view_rect.centerx / out_size[0]) * 2 - 1
        shift[1, 3] = 1 - (view_rect.centery / out_size[1]) * 2
        self._lens = (shift @ proj, view_rect, out_size)
        eye, target = self._camera(scene, planes, selected_id, home_y, dt)
        self.mvp = shift @ proj @ look_at(eye, target)
        dist = max(self._dem.half_m * 1.45, self._cam["dist"])
        gl.begin_scene(hi=True, line_width=2.0, clip=view_rect)
        scene.render(self.mvp, eye, (dist * 0.7, dist * 1.7))
        self._planes = planes
        return True

    # ------------------------------------------------------------------ camera
    def _camera(self, scene, planes, selected_id, home_y, dt):
        """Frame home and the tracked aircraft; orbit only when idle or busy.

        With one or two aircraft the camera looks at the flight path from the
        side (a three-quarter view from slightly behind the selected aircraft),
        so it crosses the screen instead of hiding behind the terrain. Every
        parameter eases toward its goal, so a new report never jerks the view.
        """
        half = self._dem.half_m
        idle_dist = half * 1.45
        if not hasattr(self, "_cam"):
            self._cam = {"yaw": self.yaw, "dist": idle_dist, "tx": 0.0, "ty": home_y + 500.0, "tz": 0.0}
        cam = self._cam
        sel = next((ac for fid, ac in planes if fid == selected_id), planes[0][1] if planes else None)

        if sel is None or len(planes) >= 3:
            cam["yaw"] += dt * 0.05
            goal = {"yaw": cam["yaw"], "dist": idle_dist, "tx": 0.0, "ty": home_y + 500.0, "tz": 0.0}
            if planes:  # busy sky: keep orbiting, centred on the traffic
                pts = np.array([scene.aircraft_world(ac) for _, ac in planes] + [(0.0, home_y, 0.0)])
                goal["tx"], goal["tz"] = float(pts[:, 0].mean()) * 0.5, float(pts[:, 2].mean()) * 0.5
                top = float(scene.aircraft_world(sel)[1])
                goal["ty"] = (home_y + top) / 2 if top > home_y + 3000.0 else goal["ty"]
                fit = [(0.0, home_y, 0.0), tuple(scene.aircraft_world(sel))]
                goal["dist"] = max(idle_dist, self._fit_dist(goal, fit, idle_dist, [EDGE_OTHER_PX, EDGE_SEL_PX]))
        else:
            pts = [(0.0, home_y, 0.0)] + [tuple(scene.aircraft_world(ac)) for _, ac in planes]
            p = scene.aircraft_world(sel)
            xs, zs = [q[0] for q in pts], [q[2] for q in pts]
            cx, cz = (min(xs) + max(xs)) / 2, (min(zs) + max(zs)) / 2
            extent = max(math.hypot(q[0] - cx, q[2] - cz) for q in pts)
            a = math.radians(sel.track_deg)
            fwd = (math.sin(a), -math.cos(a))           # direction of travel in world x/z
            best = None
            for side in (-1.0, 1.0):                    # the side nearer the current view wins
                perp = (-fwd[1] * side, fwd[0] * side)
                b = math.radians(30)
                ex, ez = perp[0] * math.cos(b) - fwd[0] * math.sin(b), perp[1] * math.cos(b) - fwd[1] * math.sin(b)
                yaw = math.atan2(ex, -ez)
                diff = abs((yaw - cam["yaw"] + math.pi) % (2 * math.pi) - math.pi)
                if best is None or diff < best[0] - 0.35:  # hysteresis: don't flip sides on noise
                    best = (diff, yaw)
            py = float(p[1])
            goal = {"yaw": best[1], "dist": 13000.0,
                    "tx": cx + (float(p[0]) - cx) * AIM_BIAS,
                    "ty": (home_y + py) / 2 + (py - home_y) / 2 * AIM_BIAS,
                    "tz": cz + (float(p[2]) - cz) * AIM_BIAS}
            sel_i = 1 + next(i for i, (_f, ac) in enumerate(planes) if ac is sel)
            margins = [EDGE_SEL_PX if i == sel_i else EDGE_OTHER_PX for i in range(len(pts))]
            # fit home and every aircraft inside the map area, altitude included: an airliner at
            # cruise sits 11 km up and a plain horizontal extent leaves it above the frame
            goal["dist"] = self._fit_dist(goal, pts, 13000.0, margins)

        k = 1.0 - math.exp(-dt / 2.2)
        d = (goal["yaw"] - cam["yaw"] + math.pi) % (2 * math.pi) - math.pi
        cam["yaw"] += d * k
        for key in ("dist", "tx", "ty", "tz"):
            cam[key] += (goal[key] - cam[key]) * k
        self.yaw = cam["yaw"]
        dist = cam["dist"]
        target = np.array([cam["tx"], cam["ty"], cam["tz"]], np.float32)
        return self._eye(cam, dist), target

    def _eye(self, c, dist=None):
        d = c["dist"] if dist is None else dist
        return np.array([c["tx"] + math.sin(c["yaw"]) * d, c["ty"] + d * 0.55,
                         c["tz"] - math.cos(c["yaw"]) * d], np.float32)

    def _fit_dist(self, goal, pts, lo: float, margins) -> float:
        """Smallest camera distance (>= lo) that keeps ``pts`` inside the map area with a margin."""
        lens = getattr(self, "_lens", None)
        if lens is None:
            return lo
        pv, rect, (w, h) = lens
        m = np.asarray(margins, np.float32)
        x0, x1 = (rect.left + m) / w * 2 - 1, (rect.right - m) / w * 2 - 1
        y0, y1 = 1 - (rect.bottom - m) / h * 2, 1 - (rect.top + m) / h * 2
        P = np.c_[np.asarray(pts, np.float32), np.ones(len(pts), np.float32)].T
        target = np.array([goal["tx"], goal["ty"], goal["tz"]], np.float32)

        def fits(d):
            v = (pv @ look_at(self._eye(goal, d), target)) @ P
            if (v[3] <= 0).any():
                return False
            x, y = v[0] / v[3], v[1] / v[3]
            return bool((x >= x0).all() and (x <= x1).all() and (y >= y0).all() and (y <= y1).all())

        hi = self._dem.half_m * 4.0
        if fits(lo):
            return lo
        if not fits(hi):
            return hi
        for _ in range(10):
            mid = (lo + hi) / 2
            lo, hi = (lo, mid) if fits(mid) else (mid, hi)
        return hi

    def project(self, world, out_size) -> Optional[Tuple[int, int]]:
        v = self.mvp @ np.array([world[0], world[1], world[2], 1.0], np.float32)
        if v[3] <= 0:
            return None
        x, y = v[0] / v[3], v[1] / v[3]
        if abs(x) > 1.1 or abs(y) > 1.1:
            return None
        return int((x * 0.5 + 0.5) * out_size[0]), int((0.5 - y * 0.5) * out_size[1])

    def labels(self, out_size):
        """(screen_pos, aircraft) for every aircraft in front of the camera."""
        if self._scene is None:
            return []
        out = []
        for fid, ac in getattr(self, "_planes", []):
            sp = self.project(self._scene.aircraft_world(ac), out_size)
            if sp:
                out.append((fid, sp, ac))
        return out

    def home_screen(self, out_size):
        if self._scene is None:
            return None
        return self.project((0.0, self._scene.y_of(self._scene.home_elev), 0.0), out_size)

    @property
    def scene(self) -> Optional[AirspaceScene]:
        return self._scene
