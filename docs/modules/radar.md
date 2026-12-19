# Radar Module

## Overview

`RadarModule` visualizes nearby aircraft, read straight from the Flightradar24 public map feed (or, with `flight_source: mqtt`, from MQTT as before). It renders a tiled map, concentric range rings, and flight metadata so operators can monitor overhead traffic.

With the OpenGL renderer and `view: 3d` (the default) the map becomes a 3D contour model of the terrain around home (Terrarium elevation tiles, cached in `.cache-gl/`), with aircraft at altitude, drop lines, trails and ATC-style tags. Aircraft are dead-reckoned from each report's timestamp, and the gap to a new report is blended out over 2.5 s, so they glide instead of jumping. With one or two aircraft the camera frames home and the traffic from the side of the flight path; it only orbits when the sky is empty or busy (three or more). The right panel shows the closest contact: route, altitude, speed, heading, range and bearing from home and the aircraft photo. Mapbox tiles are not fetched in this mode.

## Data sources

- **Positions:** `data-cloud.flightradar24.com/zones/fcgi/feed.js`, polled every `fetch_interval` seconds (8) while there is traffic and every 15 s otherwise, for a box of `fetch_radius_m` around home. No account or key is needed. FR24's details endpoint sits behind a Cloudflare challenge from the Pi, so it is not used.
- **Photos:** the Planespotters public API, by registration. Its terms ask for a contact URL in the User-Agent and a photographer credit, shown under the photo.

## Configuration

Key values read from the module config or `config.CONFIG` include:

- `flight_source`: `fr24` (default) or `mqtt` (subscribe to `services.mqtt.flights`, the old Home Assistant path).
- `fetch_radius_m` (defaults to `map_radius_m`) and `fetch_interval` (seconds, default 8).

- `map_latitude`, `map_longitude`, and `map_radius_m` to center the map and compute range rings.
- `map_distance_rings` and `map_radial_lines` to control the polar grid overlay.
- `mapbox_user`, `mapbox_style_id`, and `mapbox_token` used by `RadarController` to retrieve map tiles.
- Layout properties (`margins`, `screen_width`, `screen_height`, `show_header`) that determine where the map and flight list appear.

## Event Flow

With `flight_source: mqtt` the module subscribes to `services.mqtt.flights`; with the FR24 source a background thread feeds it. Either way it reports its own state back through the priority engine when aircraft are present.

## Display Elements

- Tile-based map with dashed course lines and concentric rings showing distance from home coordinates.
- Flight panel listing the tracked aircraft with callsign, altitude, speed, and route information.
- Home indicator labeled with cardinal and inter-cardinal directions when radial lines are enabled.
