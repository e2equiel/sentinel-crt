# Face (assistant)

A 3D face mask stitched from public-domain portraits (Fayum mummy portraits,
Rembrandt, a daguerreotype, Messerschmidt's character heads), inside a wireframe
skull. All portraits are aligned to one template, so the mask is cut into cells
and each cell shows a different stranger: eyes, nose and mouth each come from
someone else, with visible stitches between them. It is meant to look a little
wrong: patches flicker to other faces, holes open for a moment, the right eye
blinks late, and the frame tears now and then. When someone arrives the face
is cut anew and stitched in patch by patch.

Gestures warp the texture rather than the geometry: lids close over the eyes,
the eyes look around inside their sockets, brows lift and tilt, the mouth
widens and curls, and the jaw drops to show the inside of a yawning mouth.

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
rebuild it with `scripts/build_face_textures.py`.
