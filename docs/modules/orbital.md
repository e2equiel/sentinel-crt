# Orbital (ISS tracker)

Screen code `05`. Shows the International Space Station over the wireframe
globe: position at (exaggerated) altitude, past and future ground track, the
area of Earth that can see it (footprint), the day/night terminator and home.
The right panel lists live telemetry and the next pass over home with a
countdown, maximum elevation, direction and whether it will be visible to the
naked eye (ISS sunlit while the sky at home is dark).

## Data

- Orbital elements: CelesTrak TLE for NORAD 25544, refreshed every 6 hours and
  cached in `.cache-gl/iss.tle`, so a restart works offline.
- Positions and passes are propagated locally with SGP4 (`sgp4` package); no
  per-frame network traffic.
- Crew count: Open Notify `astros.json` (optional; hidden if unavailable).

## Settings (`settings/modules/orbital.yaml`, optional)

```yaml
enabled: true
path: sentinel.modules.orbital:OrbitalModule
settings:
  latitude: -34.6     # optional; defaults to the radar's map_latitude
  longitude: -58.4    # optional; defaults to the radar's map_longitude
  refresh_hours: 6
```

## Priorities

While the ISS is at least 10 degrees above the horizon at home the module
reports the `overhead` state (rule weight 60 in `settings/priorities.yaml`),
so the screen comes up by itself during a pass.
