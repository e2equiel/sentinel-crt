"""LAUNCH screen: upcoming orbital launches worldwide (The Space Devs, Launch Library 2).

A globe turns to each upcoming launch pad in turn and draws a notional ascent
arc; the HUD shows a big countdown to the next launch, the selected mission
and the upcoming manifest. Free API tier: 15 requests/hour, so the feed polls
every 30 minutes and is cached on disk.
"""

from __future__ import annotations

import math
import re
import time
from datetime import datetime, timezone
from typing import List, Optional

import numpy as np
import pygame

from sentinel.core import ScreenModule
from sentinel.modules.common.feed import Feed
from sentinel.ui import kit
from sentinel.ui.kit import clip_words

try:
    from sentinel.gl.gfx import look_at, perspective
    from sentinel.gl.globe import Globe, LineBatch, camera_distance, facing_rotation, project, xyz
except Exception:  # pragma: no cover - SDL-only installs
    Globe = None

URL = "https://ll.thespacedevs.com/2.3.0/launches/upcoming/?limit=12&mode=normal"
DWELL = 8.0


def _ts(s: Optional[str]) -> Optional[float]:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def parse(raw) -> List[dict]:
    out = []
    for r in (raw or {}).get("results", []):
        pad = r.get("pad") or {}
        loc = pad.get("location") or {}
        mission = r.get("mission") or {}
        orbit = (mission.get("orbit") or {}).get("abbrev") or ""
        lsp = r.get("launch_service_provider") or {}
        rocket = ((r.get("rocket") or {}).get("configuration") or {}).get("name") or ""
        try:
            lat, lon = float(pad.get("latitude")), float(pad.get("longitude"))
        except (TypeError, ValueError):
            lat = lon = None
        out.append({
            "name": r.get("name") or "",
            "rocket": rocket.upper(),
            "mission": (mission.get("name") or r.get("name", "").split("|")[-1]).strip().upper(),
            "type": (mission.get("type") or "").upper(),
            "orbit": orbit.upper(),
            "provider": (lsp.get("abbrev") or lsp.get("name") or "").upper(),
            "status": ((r.get("status") or {}).get("abbrev") or "").upper(),
            "net": _ts(r.get("net")),
            "precision": ((r.get("net_precision") or {}).get("abbrev") or ""),
            "pad": (pad.get("name") or "").upper(),
            "site": (loc.get("name") or "").upper(),
            "country": (loc.get("country_code") or pad.get("country_code") or ""),
            "lat": lat, "lon": lon,
            "probability": r.get("probability"),
        })
    return out


def countdown(dt: float) -> str:
    sign = "T-" if dt >= 0 else "T+"
    dt = abs(int(dt))
    d, rem = divmod(dt, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    return f"{sign}{d}D {h:02d}:{m:02d}:{s:02d}" if d else f"{sign}{h:02d}:{m:02d}:{s:02d}"


def _dest(lat, lon, bearing, dist_deg):
    la, lo, b, d = map(math.radians, (lat, lon, bearing, dist_deg))
    la2 = math.asin(math.sin(la) * math.cos(d) + math.cos(la) * math.sin(d) * math.cos(b))
    lo2 = lo + math.atan2(math.sin(b) * math.sin(d) * math.cos(la), math.cos(d) - math.sin(la) * math.sin(la2))
    return math.degrees(la2), math.degrees(lo2)


class LaunchModule(ScreenModule):
    slug = "launch"

    def __init__(self, config: Optional[dict] = None) -> None:
        super().__init__(config=config)
        self.feed: Optional[Feed] = None
        self.globe = None
        self.mvp = np.eye(4, dtype=np.float32)
        self.model = np.eye(4, dtype=np.float32)
        self.view_lat, self.view_lon = 10.0, -60.0
        self.sel = 0
        self.sel_t = time.monotonic()
        self._imminent = False

    def on_load(self) -> None:
        self.feed = Feed("launches", URL, 1800, parse, timeout=25).start()

    def on_unload(self) -> None:
        if self.feed:
            self.feed.stop()

    def on_show(self) -> None:
        if self.app:
            self.app.header_title_text = "S.E.N.T.I.N.E.L. // LAUNCH"
        self.sel, self.sel_t = 0, time.monotonic()

    def launches(self) -> List[dict]:
        now = time.time()
        data = (self.feed.data if self.feed else None) or []
        # keep launches from the last 6 hours (to show the result) and everything upcoming
        return [l for l in data if l["net"] and l["net"] > now - 6 * 3600][:10]

    def update(self, dt: float) -> None:
        ls = self.launches()
        nxt = next((l for l in ls if l["net"] > time.time()), None)
        imminent = bool(nxt and nxt["net"] - time.time() < 600 and nxt["status"] == "GO")
        if imminent:
            self.report_state("imminent", metadata={"name": nxt["name"]}, expires_in=900.0)
        elif self._imminent:
            self.report_state(None)
        self._imminent = imminent
        if not self.active:
            return
        located = [l for l in ls if l["lat"] is not None]
        if not located:
            self.view_lon += dt * 6
            return
        if time.monotonic() - self.sel_t > DWELL:
            self.sel = (self.sel + 1) % min(6, len(located))
            self.sel_t = time.monotonic()
        self.sel %= len(located)
        l = located[self.sel]
        k = 1 - math.exp(-dt * 2.2)
        # look from a little west and equatorward of the pad so the ascent arc reads across the globe
        tlon = l["lon"] + 22
        tlat = max(-45.0, min(45.0, l["lat"] - 14 * (1 if l["lat"] >= 0 else -1)))
        self.view_lon += ((tlon - self.view_lon + 540) % 360 - 180) * k
        self.view_lat += (tlat - self.view_lat) * k

    def _rects(self):
        cr = self.app.content_rect
        return pygame.Rect(cr.left, cr.top, cr.width - 216, cr.height), pygame.Rect(cr.right - 208, cr.top, 208, cr.height)

    # ------------------------------------------------------------ 3D
    def render_gl(self, gl) -> bool:  # pragma: no cover - OpenGL rendering
        if Globe is None or not self.app:
            return False
        color = self.app.current_theme_color
        if self.globe is None:
            self.globe = Globe(gl.ctx, color)
        rect, _ = self._rects()
        out = self.app.screen.get_size()
        located = [l for l in self.launches() if l["lat"] is not None]
        t = time.monotonic()
        c = [v / 255 for v in color]
        amber = [v / 255 for v in kit.AMBER]
        # pads and the ascent path only change with the selection: build them once, reveal per frame
        key = (tuple((l["lat"], l["lon"], l["orbit"]) for l in located[:6]), self.sel, tuple(color))
        if key != getattr(self, "_geo_key", None):
            static = LineBatch()
            for i, l in enumerate(located[:6]):
                sel = i == self.sel
                static.surface_circle(l["lat"], l["lon"], 1.6 if sel else 0.9, amber if sel else c, n=14)
            path = None
            if located:
                l = located[self.sel % len(located)]
                static.seg(xyz(l["lat"], l["lon"], 1.0), xyz(l["lat"], l["lon"], 1.06), [1, 1, 1])
                # notional ascent: eastward-ish (prograde), climbing
                bearing = 90 + (35 if l["orbit"] in ("SSO", "PO", "POLAR") else 0) * (1 if l["lat"] < 0 else -1)
                if l["orbit"] in ("SSO", "PO", "POLAR"):
                    bearing = 180 - 10 if l["lat"] > 0 else 10
                path = np.array([xyz(*_dest(l["lat"], l["lon"], bearing, 30 * k / 36), 1.0 + 0.16 * math.sqrt(k / 36))
                                 for k in range(37)], np.float32)
            self._geo_key, self._geo = key, (list(static.chunks), static.count, path)
        chunks, count, path = self._geo
        b = LineBatch()
        b.chunks, b.count = list(chunks), count
        if located:
            l = located[self.sel % len(located)]
            phase = (t * 0.6) % 1.0
            b.surface_circle(l["lat"], l["lon"], 2 + 8 * phase, [v * (1 - phase) for v in amber], n=36)
            grow = min(1.0, (t - self.sel_t) / 3.0)
            m = int(36 * grow) + 1
            if path is not None and m > 1:
                b.polyline(path[:m], amber)
        self.model = facing_rotation(self.view_lat, self.view_lon)
        dist = camera_distance(min(rect.height, rect.width) * 0.38, out[1], 36)
        eye = np.array([0.0, 0.0, dist], np.float32)
        proj = perspective(36, out[0] / out[1], 0.5, 50)
        shift = np.eye(4, dtype=np.float32)
        shift[0, 3] = (rect.centerx + 40) / out[0] * 2 - 1
        shift[1, 3] = 1 - (rect.centery + 10) / out[1] * 2
        self.mvp = shift @ proj @ look_at(eye, (0, 0, 0))
        gl.begin_scene(hi=True, line_width=2.0, clip=rect)
        self.globe.render(self.mvp, self.model, eye, b, tint=color)
        return True

    def _screen_of(self, lat, lon, r=1.0):
        p = self.model @ np.array([*xyz(lat, lon, r), 1.0], np.float32)
        return project(self.mvp, p[:3], self.app.screen.get_size())

    # ------------------------------------------------------------ HUD
    def render(self, surface: pygame.Surface) -> None:  # pragma: no cover - Pygame rendering
        app = self.app
        if not app:
            return
        color = app.current_theme_color
        t = app.section_time
        scene, panel = self._rects()
        ls = self.launches()
        if not ls:
            kit.text(surface, kit.typed("CONTACTING LAUNCH LIBRARY...", t, 0.3), scene.center, color, "m", "center")
            return
        now = time.time()
        nxt = next((l for l in ls if l["net"] > now), ls[0])

        # big countdown, top-left of the scene
        kit.text(surface, "NEXT LAUNCH", (scene.left, scene.top), kit.dim(color), "xs")
        cd = countdown(nxt["net"] - now)
        kit.text(surface, cd, (scene.left, scene.top + 10), kit.AMBER if nxt["net"] - now < 3600 else kit.INK, "xl")
        kit.text(surface, kit.typed(f"{nxt['rocket']} // {nxt['mission']}", t, 0.3)[:40], (scene.left, scene.top + 46), color, "s")

        # selected mission card, bottom-left, with a leader to the pad
        located = [l for l in ls if l["lat"] is not None]
        if located:
            l = located[self.sel % len(located)]
            tt = time.monotonic() - self.sel_t
            card = pygame.Rect(scene.left, scene.bottom - 74, 268, 74)
            sp = self._screen_of(l["lat"], l["lon"], 1.0)
            if sp and scene.collidepoint(sp):
                elbow = (sp[0] - 18, card.top - 10) if sp[1] > card.top else (sp[0], sp[1])
                pygame.draw.lines(surface, kit.AMBER, False, [sp, (sp[0], card.top - 10), (card.left + 30, card.top - 10), (card.left + 30, card.top)], 1)
            surface.fill((0, 0, 0, 255), card)
            kit.brackets(surface, card, kit.AMBER, 8, 2)
            kit.text(surface, kit.typed(l["mission"], tt, 0.0)[:26], (card.left + 8, card.top + 4), kit.AMBER, "m")
            kit.text(surface, f"{l['rocket']}  //  {l['provider'][:14]}", (card.left + 8, card.top + 26), kit.INK, "s")
            kit.text(surface, f"{l['pad'][:22]}  {l['country']}", (card.left + 8, card.top + 42), kit.dim(color), "xs")
            extra = " // ".join(x for x in (l["type"][:18], l["orbit"], f"{l['probability']}% WX GO" if l["probability"] else "") if x)
            kit.text(surface, extra, (card.left + 8, card.top + 56), kit.dim(color), "xs")

        # manifest panel
        body = kit.panel(surface, panel, "MANIFEST", color, t, code=f"{len(ls)} QUEUED")
        y = body.top
        for i, l in enumerate(ls[:8]):
            if kit.ease(t, 0.2 + i * 0.07, 0.2) <= 0 or y > body.bottom - 34:
                break
            when = datetime.fromtimestamp(l["net"])
            dt = l["net"] - now
            sel = located and l is located[self.sel % len(located)]
            st = l["status"]
            st_col = kit.AMBER if st == "GO" else kit.INK if st in ("SUCCESS",) else kit.RED if st in ("FAILURE", "HOLD") else kit.dim(color)
            if sel:  # dark band and an amber edge: the text keeps its contrast
                surface.fill(kit.scale(color, 0.16), (body.left - 2, y - 1, body.width + 4, 36))
                surface.fill(kit.AMBER, (body.left - 6, y - 1, 3, 36))
            kit.text(surface, when.strftime("%d %b %H:%M").upper(), (body.left, y), color, "xs")
            kit.text(surface, st or "TBD", (body.right, y), st_col, "xs", "topright")
            kit.text(surface, l["rocket"][:24], (body.left, y + 11), kit.INK if sel else color, "s")
            mission = re.sub(r"\s*\(.*?(\)|$)", "", l["mission"]).strip() or l["mission"]
            kit.text(surface, clip_words(mission.upper(), 26), (body.left, y + 24), color if sel else kit.dim(color), "xs")
            y += 40

        st = "GO FOR LAUNCH" if nxt["status"] == "GO" else nxt["status"] or "TBD"
        app.status_line = f"NEXT {nxt['rocket'][:14]} {countdown(nxt['net'] - now)} // {st}"
