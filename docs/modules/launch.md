# Launch

Screen code `09`. Upcoming orbital launches worldwide, from The Space Devs Launch Library 2 (free tier, no key).

- **Globe:** it turns to each of the next six launch pads in turn and draws a notional prograde ascent arc. The arc goes south for polar and SSO missions.
- **HUD:**
  - a large countdown to the next launch;
  - a card for the selected mission: rocket, provider, pad, mission type, orbit and weather probability;
  - the manifest of upcoming launches with their status (GO, TBD, TBC, SUCCESS and so on).

The free tier allows 15 requests per hour, so the feed polls every 30 minutes and caches the last response in `.cache-gl/feed_launches.json`.

When a launch with status GO is less than 10 minutes away, the module reports the `imminent` state; the rule for it has weight 50.
