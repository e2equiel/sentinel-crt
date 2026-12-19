"""METEO screen: local weather from Open-Meteo (no API key).

Big current conditions with a vector icon, a wind compass, a 48 h chart
(temperature line over rain-probability bars) and the next five days.
Reports a ``severe`` state for thunderstorms or strong gusts.
"""

from __future__ import annotations

import math
import time
from datetime import datetime
from typing import Optional

import pygame

from sentinel.core import ScreenModule
from sentinel.modules.common.feed import Feed, home_location
from sentinel.ui import kit

FORECAST = ("https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
            "&current=temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,"
            "pressure_msl,wind_speed_10m,wind_direction_10m,wind_gusts_10m,is_day"
            "&hourly=temperature_2m,precipitation_probability,weather_code"
            "&daily=weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset,precipitation_sum,uv_index_max"
            "&timezone=auto&forecast_days=6&wind_speed_unit=kmh")
AIR = ("https://air-quality-api.open-meteo.com/v1/air-quality?latitude={lat}&longitude={lon}"
       "&current=pm2_5,pm10,uv_index,european_aqi&timezone=auto")

DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]


def describe(code: int) -> str:
    if code == 0:
        return "CLEAR"
    if code in (1, 2):
        return "PARTLY CLOUDY"
    if code == 3:
        return "OVERCAST"
    if code in (45, 48):
        return "FOG"
    if 51 <= code <= 57:
        return "DRIZZLE"
    if code in (61, 63, 80, 81):
        return "RAIN"
    if code in (65, 82):
        return "HEAVY RAIN"
    if 66 <= code <= 77 or code in (85, 86):
        return "SNOW / SLEET"
    if code >= 95:
        return "THUNDERSTORM"
    return "--"


def compass(deg: float) -> str:
    return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][int((deg + 22.5) % 360 // 45)]


# ---------------------------------------------------------------- vector icons
def _cloud(s, c, col, r, w):
    x, y = c
    pts = []
    for cx, cy, rr, a0, a1 in ((x - r * 0.55, y + r * 0.1, r * 0.45, 90, 270), (x - r * 0.1, y - r * 0.25, r * 0.55, 150, 360),
                               (x + r * 0.5, y + r * 0.05, r * 0.42, -90, 90)):
        for a in range(int(a0), int(a1) + 1, 15):
            t = math.radians(a)
            pts.append((cx + rr * math.cos(t) * (1 if a1 != 270 else 1), cy - rr * math.sin(t)))
    pygame.draw.arc(s, col, (x - r, y - r * 0.35, r * 0.9, r * 0.9), math.radians(90), math.radians(270), w)
    pygame.draw.arc(s, col, (x - r * 0.65, y - r * 0.8, r * 1.1, r * 1.1), math.radians(10), math.radians(170), w)
    pygame.draw.arc(s, col, (x + r * 0.05, y - r * 0.4, r * 0.9, r * 0.9), math.radians(-90), math.radians(90), w)
    pygame.draw.line(s, col, (x - r * 0.55, y + r * 0.55), (x + r * 0.5, y + r * 0.55), w)


def weather_icon(surface, center, code: int, color, size: int = 20, day: bool = True, t: float = 0.0):
    x, y = center
    w = 2
    if code in (0, 1) or (code == 2):
        if day:
            r = size * (0.45 if code == 0 else 0.32)
            sx, sy = (x, y) if code == 0 else (x - size * 0.35, y - size * 0.35)
            pygame.draw.circle(surface, kit.AMBER, (int(sx), int(sy)), int(r), w)
            for k in range(8):
                a = k * math.pi / 4 + t * 0.3
                pygame.draw.line(surface, kit.AMBER, (sx + math.cos(a) * r * 1.35, sy + math.sin(a) * r * 1.35),
                                 (sx + math.cos(a) * r * 1.8, sy + math.sin(a) * r * 1.8), w)
        else:
            r = size * 0.42
            pygame.draw.arc(surface, kit.INK, (x - r, y - r, 2 * r, 2 * r), math.radians(60), math.radians(300), w)
            pygame.draw.arc(surface, kit.INK, (x - r * 0.3, y - r * 0.8, 1.6 * r, 1.6 * r), math.radians(100), math.radians(260), w)
        if code == 0:
            return
        _cloud(surface, (x + size * 0.15, y + size * 0.15), color, size * 0.6, w)
        return
    if code in (45, 48):
        for k in range(4):
            yy = y - size * 0.4 + k * size * 0.27
            pygame.draw.line(surface, color, (x - size * 0.6 + (k % 2) * 6, yy), (x + size * 0.6 - (k % 2) * 6, yy), w)
        return
    _cloud(surface, (x, y - size * 0.15), color, size * 0.7, w)
    base = y + size * 0.45
    if code >= 95:
        pts = [(x + 2, base - 4), (x - 5, base + 8), (x + 2, base + 8), (x - 4, base + 18)]
        pygame.draw.lines(surface, kit.AMBER, False, pts, w)
    elif code >= 51 and not (66 <= code <= 77 or code in (85, 86)):
        n = 2 if code in (51, 53, 55, 61, 80) else 3
        for k in range(n):
            xx = x - size * 0.4 + k * size * 0.4
            off = (t * 20 + k * 5) % 6
            pygame.draw.line(surface, kit.INK, (xx, base + off), (xx - 3, base + off + 7), w)
    elif code >= 66:
        for k in range(3):
            xx = x - size * 0.4 + k * size * 0.4
            pygame.draw.circle(surface, kit.INK, (int(xx), int(base + 5)), 2)


class MeteoModule(ScreenModule):
    slug = "meteo"

    def __init__(self, config: Optional[dict] = None) -> None:
        super().__init__(config=config)
        self.forecast: Optional[Feed] = None
        self.air: Optional[Feed] = None
        self.needle = 0.0
        self._severe = False

    def on_load(self) -> None:
        lat, lon = home_location(self)
        self.forecast = Feed("meteo", FORECAST.format(lat=lat, lon=lon), 900).start()
        self.air = Feed("air", AIR.format(lat=lat, lon=lon), 1800).start()

    def on_unload(self) -> None:
        for f in (self.forecast, self.air):
            if f:
                f.stop()

    def on_show(self) -> None:
        if self.app:
            self.app.header_title_text = "S.E.N.T.I.N.E.L. // METEO"

    def update(self, dt: float) -> None:
        data = self.forecast.data if self.forecast else None
        if not data:
            return
        cur = data.get("current", {})
        code = int(cur.get("weather_code") or 0)
        gust = float(cur.get("wind_gusts_10m") or 0)
        severe = code >= 95 or gust >= 70
        if severe:
            self.report_state("severe", metadata={"code": code, "gust": gust}, expires_in=1800.0)
        elif self._severe:
            self.report_state(None)
        self._severe = severe
        target = float(cur.get("wind_direction_10m") or 0)
        diff = (target - self.needle + 540) % 360 - 180
        self.needle += diff * min(1.0, dt * 2.0)

    # ------------------------------------------------------------ HUD
    def render(self, surface: pygame.Surface) -> None:  # pragma: no cover - Pygame rendering
        app = self.app
        if not app:
            return
        color = app.current_theme_color
        t = app.section_time
        cr = app.content_rect
        data = self.forecast.data if self.forecast else None
        if not data:
            kit.text(surface, kit.typed("CONTACTING OPEN-METEO...", t, 0.3), cr.center, color, "m", "center")
            return
        cur, hourly, daily = data.get("current", {}), data.get("hourly", {}), data.get("daily", {})
        air = (self.air.data or {}).get("current", {}) if self.air else {}
        code = int(cur.get("weather_code") or 0)
        day = bool(cur.get("is_day", 1))

        # --- current conditions (top-left)
        top = pygame.Rect(cr.left, cr.top, cr.width, 128)
        weather_icon(surface, (top.left + 34, top.top + 44), code, color, 34, day, t)
        temp = float(cur.get("temperature_2m") or 0)
        r = kit.text(surface, f"{temp:.1f}", (top.left + 80, top.top - 6), kit.INK, "xxl")
        kit.text(surface, "C", (r.right + 2, r.top + 10), color, "l")
        kit.text(surface, kit.typed(describe(code), t, 0.2), (top.left + 82, r.bottom - 6), color, "m")
        tmax = (daily.get("temperature_2m_max") or [None])[0]
        tmin = (daily.get("temperature_2m_min") or [None])[0]
        kit.text(surface, f"FEELS {float(cur.get('apparent_temperature') or 0):.0f}   HI {tmax:.0f}  LO {tmin:.0f}" if tmax is not None else "",
                 (top.left + 82, r.bottom + 16), kit.dim(color), "s")

        # --- details column
        col = pygame.Rect(top.left + 262, top.top, 168, top.height)
        rows = [("HUMIDITY", f"{cur.get('relative_humidity_2m', 0):.0f} %"),
                ("PRESSURE", f"{cur.get('pressure_msl', 0):.0f} HPA"),
                ("UV INDEX", f"{air.get('uv_index', 0):.1f}" if air else "--"),
                ("PM 2.5", f"{air.get('pm2_5', 0):.0f} UG" if air else "--")]
        sun = daily.get("sunrise") or []
        sset = daily.get("sunset") or []
        if sun and sset:
            rows.append(("SUN", f"{sun[0][11:16]}/{sset[0][11:16]}"))
        y = col.top + 2
        for i, (k, v) in enumerate(rows):
            if kit.ease(t, 0.2 + i * 0.06, 0.2) <= 0:
                break
            y = kit.kv(surface, col.left, y, col.width, k, v, color, size="s")

        # --- wind compass (top-right)
        cx, cy, rad = top.right - 62, top.top + 58, 50
        pygame.draw.circle(surface, kit.dim(color), (cx, cy), rad, 2)
        for k in range(36):
            a = math.radians(k * 10)
            r0 = rad - (8 if k % 9 == 0 else 4)
            pygame.draw.line(surface, color if k % 9 == 0 else kit.faint(color),
                             (cx + math.sin(a) * r0, cy - math.cos(a) * r0), (cx + math.sin(a) * rad, cy - math.cos(a) * rad), 1)
        for k, name in enumerate("NESW"):
            a = math.radians(k * 90)
            kit.text(surface, name, (cx + math.sin(a) * (rad + 10), cy - math.cos(a) * (rad + 10)), kit.INK if name == "N" else kit.dim(color), "xs", "center")
        # needle points where the wind blows FROM; wobble with gustiness
        spd = float(cur.get("wind_speed_10m") or 0)
        gust = float(cur.get("wind_gusts_10m") or 0)
        wob = math.sin(t * 3.1) * min(12.0, (gust - spd) * 0.6)
        a = math.radians(self.needle + wob)
        # arrow on the rim, pointing inward from where the wind comes
        ux, uy = math.sin(a), -math.cos(a)
        tip = (cx + ux * (rad - 26), cy + uy * (rad - 26))
        tail = (cx + ux * (rad - 4), cy + uy * (rad - 4))
        pygame.draw.line(surface, kit.AMBER, tail, tip, 3)
        px, py = -uy, ux
        head = [tip, (tip[0] + ux * 8 + px * 5, tip[1] + uy * 8 + py * 5), (tip[0] + ux * 8 - px * 5, tip[1] + uy * 8 - py * 5)]
        pygame.draw.polygon(surface, kit.AMBER, head)
        kit.text(surface, f"{spd:.0f}", (cx, cy - 2), kit.INK, "l", "center")
        kit.text(surface, "KM/H", (cx, cy + 14), kit.dim(color), "xs", "center")
        kit.text(surface, f"{compass(float(cur.get('wind_direction_10m') or 0))}  GUST {gust:.0f}",
                 (cx, cy + rad + 12), color, "xs", "midtop")

        # --- 48 h chart
        chart = pygame.Rect(cr.left + 30, top.bottom + 14, cr.width - 30, 112)
        times = hourly.get("time") or []
        now = datetime.now().strftime("%Y-%m-%dT%H:00")
        i0 = times.index(now) if now in times else 0
        temps = (hourly.get("temperature_2m") or [])[i0:i0 + 48]
        probs = (hourly.get("precipitation_probability") or [])[i0:i0 + 48]
        if temps:
            lo, hi = math.floor(min(temps)) - 1, math.ceil(max(temps)) + 1
            n = len(temps)
            xs = [chart.left + i * chart.width / max(n - 1, 1) for i in range(n)]
            for i, p in enumerate(probs):
                if p:
                    h = int(p / 100 * chart.height * 0.6)
                    surface.fill(kit.dim(color), (int(xs[i]) - 2, chart.bottom - h, 4, h))
            prog = kit.ease(t, 0.3, 1.2)
            m = max(2, int(n * prog))
            pts = [(xs[i], chart.bottom - (temps[i] - lo) / (hi - lo) * chart.height) for i in range(m)]
            if len(pts) > 1:
                pygame.draw.lines(surface, kit.INK, False, pts, 2)
            pygame.draw.line(surface, kit.faint(color), chart.bottomleft, chart.bottomright, 1)
            for v in (lo, (lo + hi) / 2, hi):
                yv = chart.bottom - (v - lo) / (hi - lo) * chart.height
                kit.text(surface, f"{v:.0f}", (chart.left - 6, yv), kit.dim(color), "xs", "midright")
            for i in range(0, n, 6):
                hour = times[i0 + i][11:13] if i0 + i < len(times) else ""
                kit.text(surface, hour, (xs[i], chart.bottom + 3), kit.faint(color), "xs", "midtop")
                pygame.draw.line(surface, kit.faint(color), (xs[i], chart.bottom), (xs[i], chart.bottom + 2), 1)
            imax = max(range(n), key=lambda i: temps[i])
            imin = min(range(n), key=lambda i: temps[i])
            for i in (imax, imin):
                if i < m:
                    p = pts[i]
                    pygame.draw.circle(surface, kit.AMBER, (int(p[0]), int(p[1])), 3)
                    kit.text(surface, f"{temps[i]:.0f}", (p[0], p[1] - 6), kit.AMBER, "xs", "midbottom")
            kit.text(surface, "NEXT 48 H  //  TEMP C  //  RAIN CHANCE", (chart.left, chart.top - 12), kit.faint(color), "xs")

        # --- 5 days
        strip_top = chart.bottom + 22
        dcodes = daily.get("weather_code") or []
        dates = daily.get("time") or []
        w = cr.width / 5
        for k in range(1, min(6, len(dates))):
            x = cr.left + (k - 1) * w
            if kit.ease(t, 0.6 + k * 0.08, 0.2) <= 0:
                break
            dname = DAYS[datetime.strptime(dates[k], "%Y-%m-%d").weekday()]
            kit.text(surface, dname, (x + 6, strip_top), color, "s")
            weather_icon(surface, (int(x + 22), strip_top + 36), int(dcodes[k]), color, 16, True, t)
            kit.text(surface, f"{daily['temperature_2m_max'][k]:.0f}", (x + w - 14, strip_top + 18), kit.INK, "m", "topright")
            kit.text(surface, f"{daily['temperature_2m_min'][k]:.0f}", (x + w - 14, strip_top + 38), kit.dim(color), "m", "topright")
            rain = (daily.get("precipitation_sum") or [0] * 6)[k] or 0
            if rain >= 1:
                kit.text(surface, f"{rain:.0f}MM", (x + 6, strip_top + 52), kit.dim(color), "xs")

        nxt = max(probs[:6]) if probs else 0
        app.status_line = f"{describe(code)} {temp:.0f}C // RAIN {nxt:.0f}% NEXT 6H // SOURCE OPEN-METEO"
