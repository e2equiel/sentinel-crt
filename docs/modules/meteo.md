# Meteo

Screen code `07`. Local weather from Open-Meteo, which needs no key:

- current conditions with vector icons;
- a wind compass;
- a 48-hour chart of temperature and rain chance;
- the next five days;
- humidity, pressure, UV index, PM2.5, and sunrise and sunset times.

The forecast refreshes every 15 minutes and air quality every 30. The last response is cached in `.cache-gl/feed_*.json`.

During a thunderstorm or with gusts of 70 km/h or more, the module reports the `severe` state; the rule for it has weight 70.
