# Home

Screen code `12`. The house as a schematic blueprint, live from Home Assistant:

- **Rooms:** each one shows its temperature, humidity, lights (a filled bulb when on) and climate mode, plus a pulse when there is motion.
- **Panel:** inside average vs outside, which lights are on, active motion and the climate units.

## Setup

1. In Home Assistant, create a long-lived access token: Profile > Security > Long-lived access tokens.
2. Create `settings/modules/home.yaml`. This file is gitignored because it holds the token:

```yaml
enabled: true
path: sentinel.modules.home:HomeModule
settings:
  ha_url: http://homeassistant.local:8123
  ha_token: "<token>"
  refresh_seconds: 10
  summary:
    temperature: sensor.house_temperature
    humidity: sensor.house_humidity
    outside_temperature: sensor.outdoor_temperature
  rooms:
    # rect is [x, y, w, h] on a 10 x 10 grid
    - {name: BEDROOM, rect: [0, 0, 4, 4], temperature: sensor.bedroom_t, humidity: sensor.bedroom_h,
       lights: [light.bedroom], climate: climate.bedroom_ac}
    - {name: KITCHEN, rect: [6, 0, 4, 4], temperature: sensor.kitchen_t, motion: [binary_sensor.kitchen_motion]}
    - {name: FRONT, rect: [0, 8, 10, 2], outdoor: true, temperature: sensor.outdoor_temperature}
```

3. Add `home` to the idle cycle in `settings/priorities.yaml`. It is left out by default, so an unconfigured install doesn't show an empty screen.

The screen makes one `GET /api/states` request every `refresh_seconds` and keeps only the configured entities. Errors show only their type or HTTP status, never the token.

For development, `states_file: path/to/states.json` replaces the request with a saved `/api/states` dump.
