"""Direct Flightradar24 feed for the radar (no Home Assistant in between).

A background thread polls FR24's public map feed for a box around home and
hands the radar a list of flight dicts in the same shape the old MQTT payload
had. Aircraft photos come from the Planespotters public API, looked up by
registration; its terms ask for a contact URL in the User-Agent and for the
photographer to be credited on screen.
"""

from __future__ import annotations

import math
import threading
import time
from typing import Callable, Dict, List, Optional

import requests

FEED_URL = "https://data-cloud.flightradar24.com/zones/fcgi/feed.js"
PHOTO_URL = "https://api.planespotters.net/pub/photos/reg/{reg}"
FEED_HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux aarch64) SentinelCRT/1.0"}
PHOTO_HEADERS = {"User-Agent": "SentinelCRT/1.0 (+https://github.com/e2equiel/sentinel-crt)"}
M_PER_DEG_LAT = 111_320.0

# ICAO type designators seen over Buenos Aires, for a readable MODEL line.
TYPES = {
    "A318": "AIRBUS A318", "A319": "AIRBUS A319", "A320": "AIRBUS A320", "A20N": "AIRBUS A320NEO",
    "A321": "AIRBUS A321", "A21N": "AIRBUS A321NEO", "A332": "AIRBUS A330-200", "A333": "AIRBUS A330-300",
    "A339": "AIRBUS A330-900", "A343": "AIRBUS A340-300", "A359": "AIRBUS A350-900", "A35K": "AIRBUS A350-1000",
    "A388": "AIRBUS A380", "B737": "BOEING 737-700", "B738": "BOEING 737-800", "B38M": "BOEING 737 MAX 8",
    "B739": "BOEING 737-900", "B752": "BOEING 757-200", "B763": "BOEING 767-300", "B772": "BOEING 777-200",
    "B77W": "BOEING 777-300ER", "B77L": "BOEING 777-200LR", "B788": "BOEING 787-8", "B789": "BOEING 787-9",
    "B78X": "BOEING 787-10", "B744": "BOEING 747-400", "B748": "BOEING 747-8", "E190": "EMBRAER E190",
    "E195": "EMBRAER E195", "E290": "EMBRAER E190-E2", "E295": "EMBRAER E195-E2", "E175": "EMBRAER E175",
    "AT72": "ATR 72", "AT76": "ATR 72-600", "AT75": "ATR 72-500", "C130": "LOCKHEED C-130",
    "CRJ2": "BOMBARDIER CRJ200", "CRJ9": "BOMBARDIER CRJ900", "B350": "KING AIR 350", "BE20": "KING AIR 200",
    "C208": "CESSNA CARAVAN", "PC12": "PILATUS PC-12", "LJ45": "LEARJET 45", "C25A": "CITATION CJ2",
    "C56X": "CITATION EXCEL", "GLF4": "GULFSTREAM IV", "GLEX": "GLOBAL EXPRESS", "C172": "CESSNA 172",
    "PA34": "PIPER SENECA", "SF34": "SAAB 340", "MD83": "MD-83",
}
AIRLINES = {
    "ARG": "AEROLINEAS ARGENTINAS", "AUT": "AUSTRAL", "LAN": "LATAM", "LPE": "LATAM PERU",
    "TAM": "LATAM BRASIL", "LXP": "LATAM CHILE", "FBZ": "FLYBONDI", "JAT": "JETSMART",
    "JES": "JETSMART", "ANS": "ANDES", "GLO": "GOL", "AZU": "AZUL", "AVA": "AVIANCA",
    "CMP": "COPA", "AAL": "AMERICAN", "DAL": "DELTA", "UAL": "UNITED", "IBE": "IBERIA",
    "AFR": "AIR FRANCE", "KLM": "KLM", "DLH": "LUFTHANSA", "BAW": "BRITISH AIRWAYS",
    "UAE": "EMIRATES", "ETH": "ETHIOPIAN", "QTR": "QATAR", "AEA": "AIR EUROPA", "ITY": "ITA",
    "SKU": "SKY", "BOV": "BOA", "LAP": "PARANAIR", "AMX": "AEROMEXICO", "TPU": "TACA",
    "AZP": "PARANAIR", "LVL": "LEVEL", "TTL": "TOTAL", "LAA": "LADE", "ARL": "ARGENTINA AF",
}


class FR24Feed:
    """Polls FR24 every few seconds and calls ``on_flights(list)``."""

    def __init__(self, lat: float, lon: float, radius_m: float, on_flights: Callable[[List[dict]], None],
                 interval: float = 8.0, idle_interval: float = 15.0):
        self.lat, self.lon, self.radius_m = lat, lon, radius_m
        self.on_flights = on_flights
        self.interval, self.idle_interval = interval, idle_interval
        self.status = "CONNECTING"
        self.last_ok = 0.0
        self._stop = threading.Event()
        self._session = requests.Session()
        self._thread = threading.Thread(target=self._run, name="fr24-feed", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    # ------------------------------------------------------------------ feed
    def _bounds(self) -> str:
        dlat = self.radius_m / M_PER_DEG_LAT
        dlon = dlat / max(math.cos(math.radians(self.lat)), 0.1)
        return f"{self.lat + dlat:.4f},{self.lat - dlat:.4f},{self.lon - dlon:.4f},{self.lon + dlon:.4f}"

    def _run(self) -> None:
        while not self._stop.is_set():
            flights: Optional[List[dict]] = None
            try:
                flights = self.fetch()
                self.status, self.last_ok = "ONLINE", time.time()
            except (requests.RequestException, ValueError) as exc:
                self.status = f"FEED ERROR ({type(exc).__name__})"
            if flights is not None:
                try:
                    self.on_flights(flights)
                except Exception as exc:  # never let a UI bug kill the poller
                    print(f"[radar] flight handler failed: {exc}")
            self._stop.wait(self.interval if flights else self.idle_interval)

    def fetch(self) -> List[dict]:
        params = {"bounds": self._bounds(), "faa": 1, "satellite": 1, "mlat": 1, "flarm": 1, "adsb": 1,
                  "gnd": 0, "air": 1, "vehicles": 0, "estimated": 1, "maxage": 14400, "gliders": 0, "stats": 0}
        r = self._session.get(FEED_URL, params=params, headers=FEED_HEADERS, timeout=8)
        r.raise_for_status()
        data = r.json()
        cos0 = math.cos(math.radians(self.lat))
        out = []
        for fid, row in data.items():
            if not isinstance(row, list) or len(row) < 17:
                continue
            lat, lon = float(row[1]), float(row[2])
            dn = (lat - self.lat) * M_PER_DEG_LAT
            de = (lon - self.lon) * M_PER_DEG_LAT * cos0
            if math.hypot(dn, de) > self.radius_m:
                continue
            model = str(row[8] or "")
            airline = str(row[18] or "") if len(row) > 18 else ""
            out.append({
                "id": fid,
                "callsign": str(row[13] or row[16] or row[9] or fid),
                "atc_callsign": str(row[16] or ""),
                "registration": str(row[9] or ""),
                "aircraft_code": model,
                "model": TYPES.get(model, model),
                "airline": AIRLINES.get(airline, airline),
                "latitude": lat,
                "longitude": lon,
                "track": float(row[3] or 0),
                "altitude": float(row[4] or 0),
                "speed": float(row[5] or 0),
                "vertical_speed": float(row[15] or 0),
                "squawk": str(row[6] or ""),
                "timestamp": float(row[10] or time.time()),
                "airport_origin_code": str(row[11] or ""),
                "airport_destination_code": str(row[12] or ""),
            })
        return out


_photo_cache: Dict[str, Optional[dict]] = {}


def photo_for(registration: str) -> Optional[dict]:
    """{'url', 'photographer'} for a registration, or None. Cached per run."""
    reg = registration.strip().upper()
    if not reg:
        return None
    if reg in _photo_cache:
        return _photo_cache[reg]
    info = None
    try:
        r = requests.get(PHOTO_URL.format(reg=reg), headers=PHOTO_HEADERS, timeout=8)
        r.raise_for_status()
        photos = r.json().get("photos") or []
        if photos:
            p = photos[0]
            src = (p.get("thumbnail_large") or p.get("thumbnail") or {}).get("src")
            if src:
                info = {"url": src, "photographer": str(p.get("photographer") or "")}
    except (requests.RequestException, ValueError):
        return None  # transient: don't cache, retry next time
    _photo_cache[reg] = info
    return info


__all__ = ["FR24Feed", "photo_for"]
