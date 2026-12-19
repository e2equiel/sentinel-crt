# Face (assistant)

A head assembled from pieces of public-domain portraits (Fayum mummy portraits,
Rembrandt, daguerreotypes, Messerschmidt's character heads). Each feature is a
flat textured plane stacked in depth, so the head shows parallax when it turns.
It is meant to look a little wrong: pieces tremble, sometimes a feature from
another face flashes in, the right eye blinks late, and the frame tears now
and then.

## Behaviour

- **Appears when someone stands in front.** A Frigate `person` on
  `track_camera` reports state `present` (weight 55 in `priorities.yaml`, below
  camera alerts, radar and severe weather). Each new visit assembles a new
  face and greets.
- **Follows with its gaze.** The person box's horizontal position turns the
  head and eyes; the eyes lead, the head follows slowly.
- **Speaks.** Text published on MQTT `sentinel/face/say` (plain text, or JSON
  `{"text": "...", "expression": "happy"}`) is typed out as subtitles while the
  mouth follows each letter. Without an explicit expression it is chosen from
  the sentence: apologies → sad, "!"/alerts → surprised, questions/intruders →
  suspicious, "déjame…" → thinking, greetings/confirmations → happy.

Expressions: neutral, happy, surprised, sad, suspicious, thinking.

## Settings (`settings/modules/face.yaml`)

```yaml
enabled: true
path: sentinel.modules.face:FaceModule
config:
  track_camera: ingreso        # Frigate camera on top of the TV
  track_resolution: [1920, 1088]
  mirror: true                 # camera looks out of the screen
  present_timeout: 12          # seconds without a detection before it hides
```

Frigate must have detection **enabled** on that camera.

The MQTT topic is `say_topic` in the mqtt service settings
(default `sentinel/face/say`). From Home Assistant, an automation can publish
the Assist reply there:

```yaml
action: mqtt.publish
data:
  topic: sentinel/face/say
  payload: "{{ reply }}"
```

## Atlas

`sentinel/assets/face/` — see its README for sources, licences and how to
rebuild it with `scripts/build_face_atlas.py`.
