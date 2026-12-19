# Watch Log

Screen code `10`. The last 24 hours of Frigate detections across all cameras:

- a camera × hour activity matrix, with each row scaled to that camera's busiest hour;
- a tally by object label;
- a log of the most recent events, with score and zones;
- a duotone snapshot of the latest event.

## Data

The screen reads Frigate's HTTP API at `frigate_host` (core settings, or the module's own `frigate_host`):

- **First load:** it pages back through the last 24 hours, 500 events per request.
- **After that:** every `refresh_seconds` (default 60) it reads only the last 10 minutes, so events still in progress get updated.
- **Storage:** events are kept in memory with only the fields the screen needs. Nothing is written to disk.

## Privacy

Snapshots are only fetched for cameras listed in `snapshot_cameras`. By default that list holds only the camera module's `camera_name`, the camera the Camera screen already shows. Every other camera, including indoor ones, contributes counts only.

```yaml
# settings/modules/watch.yaml
enabled: true
path: sentinel.modules.watch:WatchModule
settings:
  snapshot_cameras: [frente, garage]
```
