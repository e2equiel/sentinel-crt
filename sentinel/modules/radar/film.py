"""Radar HUD, film edition: drawn over the 3D airspace scene.

  map       full height, left of the panel; ATC-style tags per aircraft with a
            leader line, compass letters on the outer range ring, range labels
  panel     CONTACT card for the closest aircraft: callsign, type, route,
            altitude/speed/heading, distance and bearing from home, photo
  ticker    other contacts listed under the card
"""

from __future__ import annotations

import math
from typing import Optional

import pygame

from sentinel.ui import kit

PANEL_W = 208
M_PER_DEG_LAT = 111_320.0


def layout(cr: pygame.Rect):
    panel = pygame.Rect(cr.right - PANEL_W, cr.top, PANEL_W, cr.height)
    view = pygame.Rect(cr.left, cr.top, cr.width - PANEL_W - 8, cr.height)
    return view, panel


def _range_bearing(lat0, lon0, lat, lon):
    n = (lat - lat0) * M_PER_DEG_LAT
    e = (lon - lon0) * M_PER_DEG_LAT * math.cos(math.radians(lat0))
    return math.hypot(n, e), (math.degrees(math.atan2(e, n)) + 360) % 360


def _compass(deg: float) -> str:
    return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][int((deg + 22.5) % 360 // 45)]


def draw(surface, app, controller, view3d, view: pygame.Rect, panel: pygame.Rect, home_lat, home_lon):
    color = app.current_theme_color
    t = app.section_time
    size = surface.get_size()
    closest = controller.closest_flight
    closest_id = str(closest.get("id") or closest.get("callsign")) if closest else None
    flights = controller.active_flights

    kit.brackets(surface, view, kit.dim(color), arm=14, progress=kit.ease(t, 0, 0.4))
    scene = view3d.scene if view3d is not None else None
    clip = surface.get_clip()
    surface.set_clip(view)
    if scene is not None:
        # compass letters and range labels on the rings
        hy = scene.y_of(scene.home_elev)
        rmax = 20000
        for name, (e, n) in {"N": (0, 1), "E": (1, 0), "S": (0, -1), "W": (-1, 0)}.items():
            p = view3d.project((e * rmax * 1.08, hy, -n * rmax * 1.08), size)
            if p:
                kit.text(surface, name, p, kit.INK if name == "N" else color, "m", "center")
        for km in (5, 10, 15):
            p = view3d.project((km * 1000 * 0.7071, hy, km * 1000 * 0.7071), size)
            if p:
                kit.text(surface, f"{km}", p, kit.dim(color), "xs", "center")
        home = view3d.home_screen(size)
        if home:
            kit.text(surface, "HOME", (home[0], home[1] + 8), kit.INK, "xs", "midtop")

        for fid, pos, ac in view3d.labels(size):
            sel = fid == closest_id
            col = kit.INK if sel else kit.AMBER
            tag = (pos[0] + 18, pos[1] - 30)
            pygame.draw.line(surface, col, (pos[0] + 5, pos[1] - 5), (tag[0] - 2, tag[1] + 16), 1 + sel)
            kit.text(surface, ac.callsign.upper(), tag, col, "s")
            kit.text(surface, f"{int(ac.alt_ft / 100):03d} {int(ac.gs_kt):3d}", (tag[0], tag[1] + 14), col if sel else kit.dim(kit.AMBER), "xs")
            if sel:
                kit.target_box(surface, pygame.Rect(pos[0] - 9, pos[1] - 9, 18, 18), kit.INK, t)
        info = f"VERT x{scene.exag:g}   CI {scene.contour_interval:g} M   R {view3d.half_m / 1000:.0f} KM"
        kit.text(surface, info, (view.left + 8, view.bottom - 18), kit.faint(color), "xs")
    else:
        kit.text(surface, kit.typed("BUILDING TERRAIN MODEL...", t, 0.2), view.center, color, "m", "center")
    surface.set_clip(clip)

    # ---------------------------------------------------------------- panel
    body = kit.panel(surface, panel, "CONTACT", color, t, code=f"{len(flights):02d} TRK")
    if not closest:
        kit.text(surface, kit.typed("AIRSPACE CLEAR", t, 0.4), (body.left, body.top + 4), color, "l")
        kit.text(surface, "NO TRAFFIC WITHIN RANGE", (body.left, body.top + 34), kit.dim(color), "s")
        kit.text(surface, "LISTENING ON MQTT", (body.left, body.top + 52), kit.dim(color), "s")
        app.status_line = "AIRSPACE CLEAR // SCANNING"
        return
    cs = str(closest.get("callsign") or "------").upper()
    kit.text(surface, kit.typed(cs, t, 0.2, 40), (body.left, body.top), kit.INK, "xl")
    y = body.top + 40
    model = str(closest.get("model") or "").upper()
    kit.text(surface, model[:22] or "TYPE UNKNOWN", (body.left, y), color, "s")
    y += 20
    org, dst = closest.get("airport_origin_code") or "---", closest.get("airport_destination_code") or "---"
    r = kit.text(surface, str(org).upper(), (body.left, y), kit.INK, "l")
    kit.rule(surface, r.right + 6, body.right - 52, r.centery, kit.dim(color))
    pygame.draw.polygon(surface, color, [(body.right - 52, r.centery - 4), (body.right - 46, r.centery), (body.right - 52, r.centery + 4)])
    kit.text(surface, str(dst).upper(), (body.right, y), kit.INK, "l", "topright")
    y += 36
    alt = float(closest.get("altitude") or 0)
    rng, brg = None, None
    if closest.get("latitude") is not None and closest.get("longitude") is not None:
        rng, brg = _range_bearing(home_lat, home_lon, float(closest["latitude"]), float(closest["longitude"]))
    rows = [("ALTITUDE", f"{int(alt):,} FT".replace(",", " ")),
            ("GROUND SPD", f"{int(float(closest.get('speed') or 0))} KT"),
            ("HEADING", f"{int(float(closest.get('track') or 0)):03d}"),
            ("RANGE", f"{rng / 1000:.1f} KM" if rng is not None else "--"),
            ("BEARING", f"{int(brg):03d} {_compass(brg)}" if brg is not None else "--")]
    for i, (k, v) in enumerate(rows):
        if kit.ease(t, 0.4 + i * 0.07, 0.2) <= 0:
            break
        y = kit.kv(surface, body.left, y, body.width, k, v, color, size="m")
    y += 4
    kit.meter(surface, pygame.Rect(body.left, y, body.width, 8), min(alt / 40000, 1.0), color, segments=20)
    kit.text(surface, "FL" + f"{int(alt / 100):03d}", (body.right, y + 10), kit.dim(color), "xs", "topright")
    y += 26

    photo = controller.closest_flight_photo_surface
    ph = pygame.Rect(body.left, y, body.width, max(0, body.bottom - y - 40))
    if ph.height > 40:
        if photo is not None:
            pw, phh = photo.get_size()
            s = min(ph.width / pw, ph.height / phh)
            img = pygame.transform.smoothscale(photo, (int(pw * s), int(phh * s)))
            surface.blit(img, img.get_rect(center=ph.center))
        else:
            kit.text(surface, "NO IMAGE", ph.center, kit.faint(color), "s", "center")
        kit.brackets(surface, ph, kit.dim(color), arm=8)

    others = [f for f in flights if str(f.get("id") or f.get("callsign")) != closest_id]
    yy = body.bottom - 34
    for f in others[:2]:
        kit.text(surface, f"{str(f.get('callsign') or '?').upper():<8}", (body.left, yy), kit.dim(color), "s")
        kit.text(surface, f"FL{int(float(f.get('altitude') or 0) / 100):03d}", (body.right, yy), kit.dim(color), "s", "topright")
        yy += 16
    dist_txt = f" {rng / 1000:.1f} KM {_compass(brg)}" if rng is not None else ""
    app.status_line = f"TRACKING {cs}{dist_txt} // {len(flights)} CONTACTS IN RANGE"
