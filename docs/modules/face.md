# Face (assistant)

A calm, synthetic head drawn as glowing contour lines, the way a 3D scanner
sees a face: horizontal scan lines that bend over the brow, nose, lips and chin,
with small dots riding on them. It is meant to feel almost human and a little
off: perfectly symmetric, too smooth, with no human source behind it, as if
the assistant had built a face for itself. The lines crawl slowly down the
face, a brighter band sweeps over it every few seconds, and the right eye
blinks a moment after the left one. When someone arrives the face is scanned
in from the forehead down.

Everything is computed on the GPU from a few uniforms (`render.py`): the face
is a height field defined in the vertex shader, expressions warp the template
before the height is applied (brows lift and tilt, mouth corners curl, the jaw
drops), and the eyes and mouth are drawn on top as almond lids, an iris ring
with a bright pupil, and a pair of lip lines that part while talking. An
invisible depth mesh hides the lines behind the nose when the head turns. The
direction was chosen from a round of Gemini concept images (proposal 3,
"contour lines").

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
  scan_speed: 0.25             # how fast the scan lines crawl (rows per second)
  reveal_seconds: 1.6          # scan-in time when someone arrives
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
