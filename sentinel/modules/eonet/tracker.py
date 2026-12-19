"""Utility for retrieving natural events from NASA's EONET API."""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import List

import requests


class EONETTracker:
    """Fetch and cache natural event data from the EONET feed."""

    def __init__(self) -> None:
        self.base_url = "https://eonet.gsfc.nasa.gov/api/v3/events"
        self.quakes_url = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson"
        self.events: List[dict] = []
        self._eonet: List[dict] = []
        self._quakes: List[dict] = []
        self.data_lock = threading.Lock()

    def fetch_quakes(self, limit: int = 8) -> None:
        """USGS M4.5+ earthquakes of the last day, as EONET-shaped events."""
        try:
            r = requests.get(self.quakes_url, timeout=10)
            r.raise_for_status()
            quakes = []
            for f in r.json().get("features", [])[:limit]:
                props, geom = f.get("properties", {}), f.get("geometry", {})
                coords = geom.get("coordinates") or [0, 0, 0]
                ts = datetime.fromtimestamp((props.get("time") or 0) / 1000, timezone.utc)
                mag = props.get("mag") or 0
                quakes.append({
                    "title": f"M{mag:.1f} {props.get('place') or 'UNKNOWN'}",
                    "category": "Earthquakes",
                    "date": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "coordinates": coords[:2],
                    "magnitude": float(mag),
                    "depth_km": float(coords[2]) if len(coords) > 2 else None,
                })
            with self.data_lock:
                self._quakes = quakes
                self._merge()
            print(f"INFO: Found {len(quakes)} recent M4.5+ earthquakes.")
        except Exception as exc:  # pragma: no cover - network error path
            print(f"ERROR: Could not fetch USGS earthquakes: {exc}")

    def _merge(self) -> None:
        """Newest first across both feeds (caller holds the lock)."""
        self.events = sorted(self._eonet + self._quakes, key=lambda e: str(e.get("date", "")), reverse=True)

    def fetch_data(self) -> None:
        """Fetch the 20 most recent events from the NASA feed."""

        params = {
            "limit": 20,
        }
        print("INFO: Fetching EONET data from NASA API...")
        try:
            response = requests.get(self.base_url, params=params, timeout=10)
            response.raise_for_status()
            data = response.json()

            processed_events: List[dict] = []
            for event in data.get("events", []):
                geometry = event.get("geometry", [])
                if geometry:
                    geom = geometry[-1]
                    processed_events.append(
                        {
                            "title": event.get("title", "Unknown Event"),
                            "category": event["categories"][0]["title"]
                            if event.get("categories")
                            else "Uncategorized",
                            "date": geom.get("date", "N/A"),
                            "coordinates": geom.get("coordinates", [0, 0]),
                        }
                    )

            with self.data_lock:
                self._eonet = processed_events
                self._merge()

            print(f"INFO: Found {len(processed_events)} most recent natural events.")

        except requests.RequestException as exc:  # pragma: no cover - network error path
            print(f"ERROR: Could not fetch EONET data: {exc}")

    def get_events(self) -> list[dict]:
        """Return the cached events in a thread-safe way."""

        with self.data_lock:
            return list(self.events)

    def start_periodic_fetch(self, interval_hours: float = 1) -> None:
        """Schedule regular refreshes of the NASA feed."""

        self.fetch_data()
        self.fetch_quakes()
        fetch_timer = threading.Timer(interval_hours * 3600, self.start_periodic_fetch, [interval_hours])
        fetch_timer.daemon = True
        fetch_timer.start()


__all__ = ["EONETTracker"]
