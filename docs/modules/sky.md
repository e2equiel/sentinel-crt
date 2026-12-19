# Sky

Screen code `08`. A planisphere of the sky over home right now: the zenith is at the centre and the horizon on the rim, with north up and east left, as when you look up. It is computed locally and needs no network.

- **Stars:** the Yale Bright Star Catalogue down to magnitude 5.3, with constellation figures from d3-celestial (BSD). See `sentinel/assets/geo/README.md`.
- **Sun, Moon and planets:** a low-precision ephemeris (Schlyter), accurate to about a degree, in `sentinel/modules/sky/ephem.py`.
- **Reticle:** it cycles through the brightest objects above the horizon (planets, the Moon and named stars), each with a callout card.
- **Panel:** the twilight state, the Moon's phase, the next sunrise, sunset, moonrise and moonset, and the altitude and direction of each planet.

The static star layer is redrawn every 6 seconds, not every frame.

Home coordinates come from the module's `latitude`/`longitude`, or else from the radar's `map_latitude`/`map_longitude`.
