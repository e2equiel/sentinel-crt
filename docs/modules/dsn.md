# Deep Space Network

Screen code `13`. NASA's Deep Space Network live, from `eyes.nasa.gov/dsn/data/dsn.xml`, polled every 30 seconds.

- **Globe:** a slowly turning Earth with the Goldstone, Madrid and Canberra complexes.
- **Beams:** every dish that is tracking draws a beam along its real azimuth and elevation. Pulses run outward on the uplink and inward on the downlink, and the spacecraft code sits at the tip. Beam length is log-scaled with distance.
- **Panel:** the links grouped by complex, with dish, up/down arrows, spacecraft, band and data rate.
- **Card:** the farthest contact (often a Voyager).

The feed often publishes `-1` for range and light time. When it does, the screen shows the mission's operating regime from a small table (lunar orbit, Sun-Earth L1, Mars orbit, Kuiper Belt, interstellar…). That regime sets the beam length; it is never presented as a distance.

Spacecraft full names come from `eyes.nasa.gov/dsn/config.xml`, refreshed daily.
