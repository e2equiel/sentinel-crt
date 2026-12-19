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
    __slots__ = ("east", "north", "alt_ft", "track", "gs_kt", "t", "trail", "seen")

    def __init__(self):
        self.trail: list = []
        self.seen = 0.0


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
                fx = self._fixes.setdefault(fid, _Fix())
                fx.east = (float(f.get("longitude", self.lon)) - self.lon) * m_lon
                fx.north = (float(f.get("latitude", self.lat)) - self.lat) * M_PER_DEG_LAT
                fx.alt_ft = float(f.get("altitude") or 0)
                fx.track = float(f.get("track") or 0)
                fx.gs_kt = float(f.get("speed") or 0)
                fx.t = now
                fx.seen = now
            for fid in list(self._fixes):
                if fid not in live:
                    del self._fixes[fid]

    def aircraft(self, callsigns: Dict[str, str]) -> List[Tuple[str, Aircraft]]:
        """Dead-reckoned aircraft for this frame, keyed by flight id."""
        now = time.time()
        out = []
        with self._lock:
            for fid, fx in self._fixes.items():
                dt = min(now - fx.t, 60.0)
                a = math.radians(fx.track)
                v = fx.gs_kt * 0.514444
                ac = Aircraft(callsigns.get(fid, fid), fx.east + math.sin(a) * v * dt,
                              fx.north + math.cos(a) * v * dt, fx.alt_ft, fx.track, fx.gs_kt)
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
        planes = self.aircraft(callsigns)
        for _fid, ac in planes:
            p = tuple(scene.aircraft_world(ac))
            if not ac.trail or np.hypot(p[0] - ac.trail[-1][0], p[2] - ac.trail[-1][2]) > 400:
                ac.trail.append(p)
                del ac.trail[:-40]
        sel_cs = callsigns.get(selected_id) if selected_id else None
        scene.update_aircraft([ac for _, ac in planes], sel_cs)

        self.yaw += dt * 0.05
        dist = self._dem.half_m * 1.45
        home_y = scene.y_of(scene.home_elev)
        eye = np.array([math.sin(self.yaw) * dist, home_y + dist * 0.6, -math.cos(self.yaw) * dist], np.float32)
        target = np.array([0.0, home_y + 500.0, 0.0], np.float32)
        proj = perspective(40, out_size[0] / out_size[1], 300, 300000)
        # Lens shift so home sits in the middle of the visible map area, not the screen.
        shift = np.eye(4, dtype=np.float32)
        shift[0, 3] = (view_rect.centerx / out_size[0]) * 2 - 1
        shift[1, 3] = 1 - (view_rect.centery / out_size[1]) * 2
        self.mvp = shift @ proj @ look_at(eye, target)

        gl.begin_scene(hi=True, line_width=2.0, clip=view_rect)
        scene.render(self.mvp, eye, (dist * 0.7, dist * 1.7))
        self._planes = planes
        return True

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
