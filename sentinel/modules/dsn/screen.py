"""DSN screen: NASA's Deep Space Network, live (eyes.nasa.gov/dsn).

A slowly turning Earth with the three DSN complexes. Every dish that is
tracking draws a beam along its real azimuth/elevation, with pulses moving
out (uplink) or in (downlink), and the spacecraft's name at the tip. The
beam length is log-scaled with distance. The panel lists each link with
range, light time, band and data rate.
"""

from __future__ import annotations

import math
import time
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional

import numpy as np
import pygame

from sentinel.core import ScreenModule
from sentinel.modules.common.feed import Feed
from sentinel.ui import kit

try:
    from sentinel.gl.gfx import look_at, perspective
    from sentinel.gl.globe import Globe, LineBatch, camera_distance, facing_rotation, project, xyz
except Exception:  # pragma: no cover - SDL-only installs
    Globe = None

DSN_URL = "https://eyes.nasa.gov/dsn/data/dsn.xml"
CFG_URL = "https://eyes.nasa.gov/dsn/config.xml"
STATIONS = {
    "gdscc": ("GOLDSTONE", 35.4267, -116.89),
    "mdscc": ("MADRID", 40.4314, -4.2481),
    "cdscc": ("CANBERRA", -35.4014, 148.9817),
}
AU_KM = 149_597_870.7
# Where each mission operates. Used only when the feed publishes no range
# (it often sends -1): it sets the beam length and the label, never a distance.
REGIME = {
    "LRO": ("LUNAR ORBIT", 4e5), "THB": ("LUNAR ORBIT", 4e5), "THC": ("LUNAR ORBIT", 4e5), "CAPS": ("LUNAR ORBIT", 4e5),
    "KPLO": ("LUNAR ORBIT", 4e5), "CH2": ("LUNAR ORBIT", 4e5), "EM1": ("CISLUNAR", 4e5), "ART2": ("CISLUNAR", 4e5),
    "SOHO": ("SUN-EARTH L1", 1.5e6), "ACE": ("SUN-EARTH L1", 1.5e6), "WIND": ("SUN-EARTH L1", 1.5e6), "DSCO": ("SUN-EARTH L1", 1.5e6),
    "JWST": ("SUN-EARTH L2", 1.5e6), "GAIA": ("SUN-EARTH L2", 1.5e6), "EUCL": ("SUN-EARTH L2", 1.5e6), "SPHX": ("EARTH ORBIT", 4e4),
    "TESS": ("HIGH EARTH ORBIT", 3e5), "CHDR": ("HIGH EARTH ORBIT", 1.4e5), "MMS1": ("HIGH EARTH ORBIT", 1.5e5),
    "MRO": ("MARS ORBIT", 2e8), "MVN": ("MARS ORBIT", 2e8), "ODY": ("MARS ORBIT", 2e8), "TGO": ("MARS ORBIT", 2e8),
    "MEX": ("MARS ORBIT", 2e8), "M20": ("MARS SURFACE", 2e8), "MSL": ("MARS SURFACE", 2e8), "HOPE": ("MARS ORBIT", 2e8),
    "STA": ("HELIOCENTRIC", 1.5e8), "SPP": ("SOLAR PROBE", 1.5e8), "SOLO": ("HELIOCENTRIC", 1.5e8), "PSYC": ("ASTEROID BELT", 4e8),
    "LUCY": ("TROJAN TRANSFER", 6e8), "JNO": ("JUPITER ORBIT", 8e8), "EURC": ("JUPITER TRANSFER", 6e8), "JUIC": ("JUPITER TRANSFER", 6e8),
    "NHPC": ("KUIPER BELT", 9e9), "VGR1": ("INTERSTELLAR", 2.5e10), "VGR2": ("INTERSTELLAR", 2.1e10),
}


SHORT_REGIME = {"MARS SURFACE": "MARS SFC", "DEEP SPACE": "DEEP SPC", "KUIPER BELT": "KUIPER", "LUNAR ORBIT": "MOON ORB",
                "JUPITER ORBIT": "JUPITER", "ASTEROID BELT": "ASTEROID", "MARS ORBIT": "MARS ORB"}


def regime(craft: str) -> str:
    return REGIME.get(craft, ("DEEP SPACE", 0))[0]


def effective_range(l: dict) -> float:
    return l["range"] if l["range"] > 0 else REGIME.get(l["craft"], ("", 4e5))[1]
IGNORE = {"DSN", "TEST", "RSS", "GBRA"}


def parse_dsn(text: str) -> List[dict]:
    links = []
    root = ET.fromstring(text)
    station = None
    for el in root:
        if el.tag == "station":
            station = el.get("name")
            continue
        if el.tag != "dish" or station not in STATIONS:
            continue
        targets = [t for t in el.findall("target") if t.get("name") and t.get("name") not in IGNORE]
        if not targets:
            continue
        tgt = targets[0]
        down = [s for s in el.findall("downSignal") if s.get("active") == "true"]
        up = [s for s in el.findall("upSignal") if s.get("active") == "true"]

        def f(v, d=-1.0):
            try:
                return float(v)
            except (TypeError, ValueError):
                return d

        rate = max((f(s.get("dataRate"), 0) for s in down), default=0.0)
        band = (down or up)[0].get("band", "") if (down or up) else ""
        links.append({
            "station": station, "dish": el.get("name", ""), "az": f(el.get("azimuthAngle"), 0), "el": f(el.get("elevationAngle"), 0),
            "craft": tgt.get("name", "").upper(), "range": f(tgt.get("downlegRange")), "rtlt": f(tgt.get("rtlt")),
            "rate": rate, "band": band, "up": bool(up), "down": bool(down),
        })
    return links


def parse_cfg(text: str) -> Dict[str, str]:
    root = ET.fromstring(text)
    out = {}
    for sc in root.iter("spacecraft"):
        if sc.get("name"):
            out[sc.get("name").upper()] = (sc.get("friendlyName") or sc.get("name")).upper()
    return out


def fmt_range(km: float) -> str:
    if km <= 0:
        return "--"
    if km > 0.1 * AU_KM:
        return f"{km / AU_KM:.2f} AU"
    if km > 1e6:
        return f"{km / 1e6:.1f}M KM"
    return f"{km:,.0f} KM".replace(",", " ")


def fmt_light(rtlt: float) -> str:
    if rtlt <= 0:
        return "--"
    one = rtlt / 2
    if one >= 3600:
        return f"{one / 3600:.1f} LH"
    if one >= 60:
        return f"{one / 60:.1f} LMIN"
    return f"{one:.2f} LS"


def fmt_rate(bps: float) -> str:
    if bps >= 1e6:
        return f"{bps / 1e6:.1f} MB/S"
    if bps >= 1e3:
        return f"{bps / 1e3:.1f} KB/S"
    return f"{bps:.0f} B/S" if bps else "CARRIER"


def _enu(lat, lon):
    p = np.array(xyz(lat, lon, 1.0))
    n = np.array(xyz(lat + 0.01, lon, 1.0)) - p
    e = np.array(xyz(lat, lon + 0.01, 1.0)) - p
    return e / np.linalg.norm(e), n / np.linalg.norm(n), p


class DsnModule(ScreenModule):
    slug = "dsn"

    def __init__(self, config: Optional[dict] = None) -> None:
        super().__init__(config=config)
        self.feed: Optional[Feed] = None
        self.names: Optional[Feed] = None
        self.globe = None
        self.mvp = np.eye(4, dtype=np.float32)
        self.model = np.eye(4, dtype=np.float32)
        self.view_lon = -60.0
        self.tips: List[tuple] = []

    def on_load(self) -> None:
        self.feed = Feed("dsn", DSN_URL, 30, lambda s: parse_dsn(s), text=True).start()
        self.names = Feed("dsn_cfg", CFG_URL, 24 * 3600, lambda s: parse_cfg(s), text=True).start()

    def on_unload(self) -> None:
        for f in (self.feed, self.names):
            if f:
                f.stop()

    def on_show(self) -> None:
        if self.app:
            self.app.header_title_text = "S.E.N.T.I.N.E.L. // DEEP SPACE NETWORK"

    def links(self) -> List[dict]:
        return (self.feed.data if self.feed else None) or []

    def craft_name(self, craft: str) -> str:
        names = (self.names.data if self.names else None) or {}
        return names.get(craft, craft)

    def update(self, dt: float) -> None:
        if self.active:
            self.view_lon += dt * 4.0

    def _rects(self):
        cr = self.app.content_rect
        return pygame.Rect(cr.left, cr.top, cr.width - 226, cr.height), pygame.Rect(cr.right - 218, cr.top, 218, cr.height)

    # ------------------------------------------------------------ 3D
    def render_gl(self, gl) -> bool:  # pragma: no cover - OpenGL rendering
        if Globe is None or not self.app:
            return False
        color = self.app.current_theme_color
        if self.globe is None:
            self.globe = Globe(gl.ctx, color)
        rect, _ = self._rects()
        out = self.app.screen.get_size()
        t = time.monotonic()
        c = np.array([v / 255 for v in color])
        amber = np.array([v / 255 for v in kit.AMBER])
        ink = np.array([v / 255 for v in kit.INK])
        if getattr(self, "_rings", None) is None:  # the three complexes never move: build their rings once
            rings = LineBatch()
            for code, (_, lat, lon) in STATIONS.items():
                rings.surface_circle(lat, lon, 2.2, amber, n=16)
                rings.surface_circle(lat, lon, 0.8, amber, n=10)
            self._rings = (list(rings.chunks), rings.count)
        b = LineBatch()
        b.chunks, b.count = list(self._rings[0]), self._rings[1]
        links = self.links()
        if getattr(self, "_geo_src", None) is not links:
            # static per-link geometry, rebuilt only when the feed changes
            P0, D, L, UP, DN = [], [], [], [], []
            tips = []
            static = []
            for l in links:
                _, lat, lon = STATIONS[l["station"]]
                e, n, u = _enu(lat, lon)
                az, el = math.radians(l["az"]), math.radians(max(l["el"], 3.0))
                d = math.cos(el) * (math.sin(az) * e + math.cos(az) * n) + math.sin(el) * u
                length = 0.22 + 0.17 * max(0.0, math.log10(effective_range(l) / 1e4))
                p0 = u * 1.01
                P0.append(p0); D.append(d); L.append(length); UP.append(l["up"]); DN.append(l["down"])
                static.append((p0, p0 + d * length))
                tips.append((l, p0 + d * length))
            self._geo = (np.array(P0).reshape(-1, 3), np.array(D).reshape(-1, 3), np.array(L), np.array(UP, bool), np.array(DN, bool), static)
            self._geo_src = links
            self.tips = tips
        P0, D, L, UP, DN, static = self._geo
        for q0, q1 in static:
            b.seg(tuple(q0), tuple(q1), c * 0.75)
        if len(L):
            idx = np.arange(len(L))[:, None]
            k = np.arange(3)[None, :] / 3
            for mask, sgn, phase, ln, col in ((DN, -1, 0.13, 0.05, ink), (UP, 1, 0.29, 0.035, amber)):
                if not mask.any():
                    continue
                s_ = (t * 0.5 + k + idx * phase) % 1.0
                if sgn < 0:
                    s_ = 1 - s_
                s_ = s_[mask]                                  # (m, 3)
                p0, d, length = P0[mask], D[mask], L[mask]
                q = p0[:, None, :] + d[:, None, :] * (length[:, None] * s_)[..., None]
                q2 = q + d[:, None, :] * ln
                seg = np.empty((q.shape[0] * 3 * 2, 7), np.float32)
                seg[0::2, :3] = q.reshape(-1, 3)
                seg[1::2, :3] = q2.reshape(-1, 3)
                seg[:, 3:6] = col
                seg[:, 6] = 1.0
                b.chunks.append(seg)
                b.count += len(seg)
        self.model = facing_rotation(18.0, self.view_lon)
        dist = camera_distance(min(rect.height, rect.width) * 0.31, out[1], 36)
        eye = np.array([0.0, 0.0, dist], np.float32)
        proj = perspective(36, out[0] / out[1], 0.3, 60)
        shift = np.eye(4, dtype=np.float32)
        shift[0, 3] = rect.centerx / out[0] * 2 - 1
        shift[1, 3] = 1 - (rect.centery + 8) / out[1] * 2
        self.mvp = shift @ proj @ look_at(eye, (0, 0, 0))
        gl.begin_scene(hi=True, line_width=2.0, clip=rect)
        self.globe.render(self.mvp, self.model, eye, b, tint=color)
        return True

    # ------------------------------------------------------------ HUD
    def render(self, surface: pygame.Surface) -> None:  # pragma: no cover - Pygame rendering
        app = self.app
        if not app:
            return
        color = app.current_theme_color
        t = app.section_time
        scene, panel = self._rects()
        links = self.links()
        if not links:
            kit.text(surface, kit.typed("ACQUIRING DSN NOW...", t, 0.3), scene.center, color, "m", "center")
            return
        size = app.screen.get_size()
        # spacecraft labels at beam tips (only those facing the camera side)
        placed: List[pygame.Rect] = []
        for l, p in self.tips:
            wp = self.model @ np.array([*p, 1.0], np.float32)
            if wp[2] < -0.2:
                continue
            sp = project(self.mvp, wp[:3], size)
            if not sp or not scene.collidepoint(sp):
                continue
            r = pygame.Rect(0, 0, kit.text_width(l["craft"], "xs") + 4, 12)
            r.midbottom = (sp[0], sp[1] - 2)
            if any(r.colliderect(o) for o in placed):
                continue
            placed.append(r)
            kit.text(surface, l["craft"], r.topleft, kit.INK, "xs")
        for code, (name, lat, lon) in STATIONS.items():
            wp = self.model @ np.array([*xyz(lat, lon, 1.0), 1.0], np.float32)
            if wp[2] > 0.1:
                sp = project(self.mvp, wp[:3], size)
                if sp:
                    kit.text(surface, name, (sp[0] + 8, sp[1] + 4), kit.AMBER, "xs")

        # farthest contact callout (usually a Voyager)
        far = max(links, key=effective_range)
        card = pygame.Rect(scene.left, scene.bottom - 56, 250, 56)
        surface.fill((0, 0, 0, 255), card)
        kit.brackets(surface, card, kit.AMBER, 8, 2)
        kit.text(surface, "FARTHEST CONTACT", (card.left + 8, card.top + 4), kit.dim(color), "xs")
        kit.text(surface, kit.typed(self.craft_name(far["craft"])[:26], t, 0.4), (card.left + 8, card.top + 16), kit.AMBER, "m")
        detail = (f"{fmt_range(far['range'])}  //  SIGNAL {fmt_light(far['rtlt'])} ONE WAY" if far["range"] > 0
                  else f"{regime(far['craft'])}  //  {far['dish']} {STATIONS[far['station']][0]}")
        kit.text(surface, detail, (card.left + 8, card.top + 38), kit.INK, "xs")

        # ---- link table grouped by complex
        body = kit.panel(surface, panel, "ACTIVE LINKS", color, t, code=f"{len(links)} DISHES")
        y = body.top
        for label, x, anchor in (("#", body.left + 2, "topleft"), ("CRAFT", body.left + 22, "topleft"),
                                 ("DOWN B/S", body.left + 72, "topleft"), ("TARGET", body.right, "topright")):
            kit.text(surface, label, (x, y), kit.faint(color), "xs", anchor)
        y += 15
        row = 0
        for code, (name, _, _) in STATIONS.items():
            ls = sorted((l for l in links if l["station"] == code), key=lambda l: -effective_range(l))
            if y > body.bottom - 30:
                break
            kit.text(surface, name, (body.left, y), kit.AMBER, "s")
            kit.text(surface, f"{len(ls)}", (body.right, y), kit.dim(color), "s", "topright")
            y += 17
            for l in ls:
                if y > body.bottom - 26 or kit.ease(t, 0.2 + row * 0.05, 0.15) <= 0:
                    break
                row += 1
                # one line per dish: number, craft, band and rate, where it is
                kit.text(surface, l["dish"][-2:], (body.left + 2, y), kit.dim(color), "xs")
                kit.text(surface, l["craft"][:6], (body.left + 22, y), kit.INK, "xs")
                rate = fmt_rate(l["rate"]).replace("B/S", "").strip() if l["rate"] else ""
                kit.text(surface, f"{l['band']} {rate}".strip() if l["band"] else "CARRIER", (body.left + 72, y),
                         color if l["down"] else kit.dim(color), "xs")
                where = fmt_range(l["range"]) if l["range"] > 0 else regime(l["craft"])
                kit.text(surface, SHORT_REGIME.get(where, where)[:9], (body.right, y), kit.dim(color), "xs", "topright")
                y += 14
            y += 4
        app.status_line = f"{len({l['craft'] for l in links})} CRAFT IN CONTACT // FARTHEST {far['craft']}"
