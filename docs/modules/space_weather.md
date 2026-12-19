# Space Weather

Screen code `06`. A not-to-scale scene of the Sun, the solar wind and Earth, driven by live NOAA SWPC data:

- The wireframe Sun rotates and shows coronal loops.
- Solar-wind streams flow toward Earth at the measured proton speed.
- Earth's bow shock moves in or out with the wind's ram pressure (density x speed²).

The right panel shows:

- the current NOAA R/S/G scales;
- the planetary Kp index for the last three days, with the G1 storm threshold marked;
- the GOES X-ray flare class with a 24 h log-scale sparkline;
- solar wind speed and density, and IMF Bz (amber below -5 nT, red below -10 nT).

## Data

Everything is fetched every 5 minutes from `services.swpc.noaa.gov`, with no key:

- `products/noaa-planetary-k-index.json`
- `json/goes/primary/xrays-1-day.json`
- `json/rtsw/rtsw_wind_1m.json`
- `json/rtsw/rtsw_mag_1m.json` (newest row from the active spacecraft)
- `products/noaa-scales.json`

## Priorities

During a geomagnetic storm (Kp >= 6 or NOAA G2 or higher), the module reports the `storm` state. The rule for it has weight 40 in `settings/priorities.yaml`.
