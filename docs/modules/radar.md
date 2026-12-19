# Radar Module

## Overview

`RadarModule` visualizes nearby aircraft reported over MQTT. It renders a tiled map, concentric range rings, and flight metadata so operators can monitor overhead traffic.

With the OpenGL renderer and `view: 3d` (the default) the map becomes a 3D contour model of the terrain around home (Terrarium elevation tiles, cached in `.cache-gl/`), slowly orbiting, with aircraft at altitude, drop lines, trails and ATC-style tags. The right panel shows the closest contact: route, altitude, speed, heading, range and bearing from home, a flight-level meter and the aircraft photo. Mapbox tiles are not fetched in this mode.

## Configuration

Key values read from `config.CONFIG` include:

- `map_latitude`, `map_longitude`, and `map_radius_m` to center the map and compute range rings.
- `map_distance_rings` and `map_radial_lines` to control the polar grid overlay.
- `mapbox_user`, `mapbox_style_id`, and `mapbox_token` used by `RadarController` to retrieve map tiles.
- Layout properties (`margins`, `screen_width`, `screen_height`, `show_header`) that determine where the map and flight list appear.

## Event Flow

The module subscribes to `services.mqtt.flights` for flight updates and reports its own state back through the priority engine when aircraft are present.

## Display Elements

- Tile-based map with dashed course lines and concentric rings showing distance from home coordinates.
- Flight panel listing the tracked aircraft with callsign, altitude, speed, and route information.
- Home indicator labeled with cardinal and inter-cardinal directions when radial lines are enabled.
