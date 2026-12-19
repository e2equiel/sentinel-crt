# World

Screen code `15`. Day and night over a flat world map, computed locally with no network:

- Natural Earth coastlines.
- The live terminator, with dot shading that gets denser through civil, nautical and astronomical twilight into full night.
- The points on Earth directly under the Sun and the Moon.
- Home, from the module's `latitude`/`longitude` or the radar's `map_latitude`/`map_longitude`.
- A column of city clocks, each marked as in day or night.

The map layer is cached, and the night shading is recomputed once a minute.
