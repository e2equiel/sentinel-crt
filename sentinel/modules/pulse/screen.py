"""PULSE screen: Argentine economy at a glance.

Dollar quotes (official, blue, MEP, CCL) from DolarApi, a 120-day blue vs
official chart with the gap, country risk and monthly inflation from
ArgentinaDatos, and BTC/ETH from CoinGecko. All keyless public APIs.
"""

from __future__ import annotations

import math
from typing import Optional

import pygame

from sentinel.core import ScreenModule
from sentinel.modules.common.feed import Feed
from sentinel.ui import kit

DOLARES = "https://dolarapi.com/v1/dolares"
HIST = "https://api.argentinadatos.com/v1/cotizaciones/dolares/{casa}"
RIESGO = "https://api.argentinadatos.com/v1/finanzas/indices/riesgo-pais"
INFLACION = "https://api.argentinadatos.com/v1/finanzas/indices/inflacion"
CRYPTO = "https://api.coingecko.com/api/v3/simple/price?ids=bitcoin,ethereum&vs_currencies=usd&include_24hr_change=true"

QUOTES = [("oficial", "OFFICIAL"), ("blue", "BLUE"), ("bolsa", "MEP"), ("contadoconliqui", "CCL")]


def _tail(n):
    return lambda raw: raw[-n:] if isinstance(raw, list) else raw


def _fmt(v: float) -> str:
    return f"{v:,.0f}".replace(",", ".")


class PulseModule(ScreenModule):
    slug = "pulse"

    def __init__(self, config: Optional[dict] = None) -> None:
        super().__init__(config=config)
        self.feeds = {}

    def on_load(self) -> None:
        self.feeds = {
            "dolares": Feed("dolares", DOLARES, 600),
            "blue": Feed("hist_blue", HIST.format(casa="blue"), 6 * 3600, prepare=_tail(120)),
            "oficial": Feed("hist_oficial", HIST.format(casa="oficial"), 6 * 3600, prepare=_tail(120)),
            "riesgo": Feed("riesgo", RIESGO, 3 * 3600, prepare=_tail(120)),
            "inflacion": Feed("inflacion", INFLACION, 12 * 3600, prepare=_tail(13)),
            "crypto": Feed("crypto", CRYPTO, 600),
        }
        for f in self.feeds.values():
            f.start()

    def on_unload(self) -> None:
        for f in self.feeds.values():
            f.stop()

    def on_show(self) -> None:
        if self.app:
            self.app.header_title_text = "S.E.N.T.I.N.E.L. // PULSE"

    def _d(self, k):
        f = self.feeds.get(k)
        return f.data if f else None

    # ------------------------------------------------------------ HUD
    def render(self, surface: pygame.Surface) -> None:  # pragma: no cover - Pygame rendering
        app = self.app
        if not app:
            return
        color = app.current_theme_color
        t = app.section_time
        cr = app.content_rect
        dol = {d.get("casa"): d for d in (self._d("dolares") or [])}
        if not dol:
            kit.text(surface, kit.typed("CONTACTING DOLARAPI...", t, 0.3), cr.center, color, "m", "center")
            return

        # ---- quote tiles
        left_w = cr.width - 206
        w = (left_w - 3 * 8) // 4
        hb = self._d("blue") or []
        prev_blue = hb[-2]["venta"] if len(hb) >= 2 else None
        for i, (casa, label) in enumerate(QUOTES):
            d = dol.get(casa)
            box = pygame.Rect(cr.left + i * (w + 8), cr.top, w, 62)
            p = kit.ease(t, 0.1 + i * 0.08, 0.3)
            if p <= 0:
                continue
            kit.brackets(surface, box, color if casa != "blue" else kit.AMBER, 7, 2, p)
            kit.text(surface, label, (box.left + 6, box.top + 4), kit.dim(color), "xs")
            if d and d.get("venta"):
                kit.text(surface, _fmt(d["venta"]), (box.left + 6, box.top + 16), kit.INK if casa != "blue" else kit.AMBER, "l")
                kit.text(surface, f"BUY {_fmt(d['compra'])}" if d.get("compra") else "", (box.left + 6, box.top + 44), kit.dim(color), "xs")
                if casa == "blue" and prev_blue:
                    ch = (d["venta"] - prev_blue) / prev_blue * 100
                    kit.text(surface, f"{ch:+.1f}%", (box.right - 6, box.top + 4), kit.RED if ch > 0 else color, "xs", "topright")

        # ---- blue vs official chart
        ho = self._d("oficial") or []
        chart = pygame.Rect(cr.left + 34, cr.top + 92, left_w - 40, 200)
        kit.text(surface, f"ARS PER USD // BLUE VS OFFICIAL // LAST {len(hb)} DAYS", (cr.left, cr.top + 74), kit.dim(color), "xs")
        series = [(hb, kit.AMBER), (ho, kit.INK)]
        vals = [x["venta"] for s, _ in series for x in s if x.get("venta")]
        if vals:
            lo, hi = min(vals) * 0.98, max(vals) * 1.02
            for v in (lo, (lo + hi) / 2, hi):
                yv = chart.bottom - (v - lo) / (hi - lo) * chart.height
                kit.text(surface, _fmt(v), (chart.left - 4, yv), kit.faint(color), "xs", "midright")
                for x in range(chart.left, chart.right, 6):
                    surface.fill(kit.faint(color), (x, int(yv), 2, 1))
            prog = kit.ease(t, 0.4, 1.2)
            for s, col in series:
                n = len(s)
                if n < 2:
                    continue
                m = max(2, int(n * prog))
                pts = [(chart.left + i * chart.width / (n - 1), chart.bottom - (s[i]["venta"] - lo) / (hi - lo) * chart.height)
                       for i in range(m)]
                pygame.draw.lines(surface, col, False, pts, 2)
                pygame.draw.circle(surface, col, (int(pts[-1][0]), int(pts[-1][1])), 3)
            # gap between the two, latest
            if dol.get("blue") and dol.get("oficial"):
                gap = (dol["blue"]["venta"] / dol["oficial"]["venta"] - 1) * 100
                kit.text(surface, f"GAP {gap:+.1f}%", (chart.right, chart.top - 2), kit.AMBER if abs(gap) > 10 else color, "s", "topright")
            kit.text(surface, "BLUE", (chart.left + 4, chart.bottom + 4), kit.AMBER, "xs")
            kit.text(surface, "OFFICIAL", (chart.left + 44, chart.bottom + 4), kit.INK, "xs")

        # ---- other quotes strip
        y = chart.bottom + 22
        extras = [("mayorista", "WHOLESALE"), ("tarjeta", "CARD"), ("cripto", "CRYPTO")]
        x = cr.left
        for casa, label in extras:
            d = dol.get(casa)
            if d and d.get("venta"):
                r = kit.text(surface, label, (x, y), kit.dim(color), "xs")
                r = kit.text(surface, _fmt(d["venta"]), (r.right + 6, y - 3), kit.INK, "m")
                x = r.right + 18
        crypto = self._d("crypto") or {}
        y += 22
        x = cr.left
        for k, label in (("bitcoin", "BTC"), ("ethereum", "ETH")):
            c = crypto.get(k)
            if not c:
                continue
            r = kit.text(surface, label, (x, y), kit.dim(color), "xs")
            r = kit.text(surface, f"USD {_fmt(c['usd'])}", (r.right + 6, y - 3), kit.INK, "m")
            ch = c.get("usd_24h_change") or 0
            r = kit.text(surface, f"{ch:+.1f}%", (r.right + 6, y), color if ch >= 0 else kit.RED, "xs")
            x = r.right + 18

        # ---- right panel: country risk and inflation
        panel = pygame.Rect(cr.right - 196, cr.top, 196, cr.height)
        body = kit.panel(surface, panel, "INDICATORS", color, t, code="AR")
        rp = self._d("riesgo") or []
        y = body.top
        if rp:
            cur = rp[-1]["valor"]
            prev = rp[-2]["valor"] if len(rp) > 1 else cur
            kit.text(surface, "COUNTRY RISK", (body.left, y), kit.dim(color), "xs")
            r = kit.text(surface, f"{cur:.0f}", (body.left, y + 10), kit.INK, "xl")
            kit.text(surface, "BP", (r.right + 4, r.bottom - 22), color, "s")
            d = cur - prev
            kit.text(surface, f"{d:+.0f} BP 1D", (body.right, y + 22), color if d <= 0 else kit.RED, "s", "topright")
            kit.sparkline(surface, pygame.Rect(body.left, y + 52, body.width, 34), [x["valor"] for x in rp], kit.dim(color))
            kit.text(surface, f"{len(rp)} SESSIONS // {rp[0]['fecha'][5:]} > {rp[-1]['fecha'][5:]}", (body.left, y + 88), kit.faint(color), "xs")
            y += 106
        inf = self._d("inflacion") or []
        if inf:
            kit.rule(surface, body.left, body.right, y, kit.faint(color))
            y += 6
            last = inf[-1]
            kit.text(surface, "MONTHLY CPI", (body.left, y), kit.dim(color), "xs")
            r = kit.text(surface, f"{last['valor']:.1f}%", (body.left, y + 10), kit.INK, "xl")
            kit.text(surface, last["fecha"][:7], (body.right, y + 22), color, "s", "topright")
            yearly = (math.prod(1 + x["valor"] / 100 for x in inf[-12:]) - 1) * 100
            kit.text(surface, f"12-MONTH {yearly:.0f}%", (body.right, y + 38), kit.dim(color), "xs", "topright")
            inf = inf[-12:]
            bars = pygame.Rect(body.left, y + 60, body.width, 70)
            mx = max(x["valor"] for x in inf) or 1
            bw = bars.width / len(inf)
            for i, x in enumerate(inf):
                h = max(2, int(x["valor"] / mx * bars.height * kit.ease(t, 0.6 + i * 0.03, 0.3)))
                bx = bars.left + int(i * bw)
                surface.fill(kit.INK if i == len(inf) - 1 else color, (bx, bars.bottom - h, max(2, int(bw) - 3), h))
                month = "JFMAMJJASOND"[int(x["fecha"][5:7]) - 1]
                kit.text(surface, month, (bx + (int(bw) - 3) / 2, bars.bottom + 2), kit.dim(color), "xs", "midtop")
            peak = max(range(len(inf)), key=lambda i: inf[i]["valor"])
            kit.text(surface, f"PEAK {inf[peak]['valor']:.1f}% // {inf[peak]['fecha'][:7]}", (body.left, bars.bottom + 18), kit.faint(color), "xs")

        blue = dol.get("blue", {}).get("venta")
        app.status_line = f"USD BLUE {_fmt(blue) if blue else '--'} // COUNTRY RISK {rp[-1]['valor'] if rp else '--'} BP"
