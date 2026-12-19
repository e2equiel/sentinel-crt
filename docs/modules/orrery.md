# Orrery

Screen code `14`. The solar system today in 3D, computed locally with the same low-precision ephemeris as the Sky screen (`sentinel/modules/sky/ephem.py`, which now includes Uranus and Neptune). It needs no network.

- **Orbits and positions:** all eight planets on a log-compressed distance scale, `2.6·log10(1 + 4r)`, so the inner and outer planets share the view.
- **Trails:** each planet has a 30-day trail.
- **Voyagers:** dashed arrows point to the approximate directions in which Voyager 1 and 2 are leaving the system.
- **Panel:**
  - each planet's distance from the Sun and from Earth (AU) and the one-way light time;
  - today's closest planet;
  - the signal delay to Mars.
