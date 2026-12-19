"""Small helpers shared by the data-driven screens."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

import requests

CACHE_DIR = Path(__file__).resolve().parents[3] / ".cache-gl"
USER_AGENT = "sentinel-crt/1.0 (home display)"


class Feed:
    """Fetch a JSON URL every ``interval`` seconds in a background thread.

    ``parse`` turns the response JSON into whatever the screen needs. ``prepare``
    trims the raw JSON first (for example to the last N points of a long
    history) and is what gets cached. The last good response is cached on disk
    so a restart shows data immediately and does not hammer rate-limited APIs.
    """

    def __init__(self, name: str, url: str | Callable[[], str], interval: float,
                 parse: Callable[[Any], Any] = lambda x: x, timeout: float = 15.0,
                 min_cache_age: float = 0.0, prepare: Callable[[Any], Any] = lambda x: x,
                 text: bool = False):
        self.name = name
        self.url = url
        self.interval = interval
        self.parse = parse
        self.prepare = prepare
        self.text = text  # keep the body as a string (XML feeds) instead of decoding JSON
        self.timeout = timeout
        self.data: Any = None
        self.updated = 0.0
        self.error: Optional[str] = None
        self._stop = threading.Event()
        self._cache = CACHE_DIR / f"feed_{name}.json"
        self._min_cache_age = min_cache_age or interval
        self._load_cache()

    def _load_cache(self):
        try:
            raw = json.loads(self._cache.read_text())
            self.data = self.parse(raw)
            self.updated = self._cache.stat().st_mtime
        except Exception:
            pass

    def fetch(self):
        url = self.url() if callable(self.url) else self.url
        try:
            r = requests.get(url, timeout=self.timeout, headers={"User-Agent": USER_AGENT})
            r.raise_for_status()
            raw = self.prepare(r.text if self.text else r.json())
            self.data = self.parse(raw)
            self.updated = time.time()
            self.error = None
            try:
                CACHE_DIR.mkdir(parents=True, exist_ok=True)
                self._cache.write_text(json.dumps(raw))
            except OSError:
                pass
        except Exception as exc:  # pragma: no cover - network
            self.error = str(exc)[:80]
            print(f"WARNING: feed {self.name}: {self.error}")

    def start(self):
        def loop():
            age = time.time() - self.updated if self.updated else float("inf")
            wait = 0.0 if age >= self._min_cache_age else self._min_cache_age - age
            while not self._stop.wait(wait):
                self.fetch()
                wait = self.interval
        threading.Thread(target=loop, daemon=True, name=f"feed-{self.name}").start()
        return self

    def stop(self):
        self._stop.set()


def home_location(module) -> tuple[float, float]:
    """Home coordinates: the module's own latitude/longitude, else the radar's."""
    cfg = getattr(module, "config", None) or {}
    lat, lon = cfg.get("latitude"), cfg.get("longitude")
    if lat is None or lon is None:
        manager = getattr(module, "manager", None)
        radar = getattr(manager, "modules", {}).get("radar") if manager else None
        rcfg = getattr(radar, "config", {}) or {}
        lat, lon = rcfg.get("map_latitude", 0.0), rcfg.get("map_longitude", 0.0)
    return float(lat), float(lon)
