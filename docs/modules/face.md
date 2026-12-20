# Face (assistant)

A calm, synthetic head drawn as glowing contour lines: lines that run across
the forehead, wrap around the eyes, follow the nose and close around the lips,
with small dots riding on them. It is meant to feel almost human and a little
off, as if the assistant had built a face for itself. A brighter band sweeps
over it every few seconds and the right eye blinks a moment after the left
one. When someone arrives the face is scanned in from the forehead down.

The lines are traced from the chosen concept image (Gemini, proposal 3,
"contour lines", a synthetic face with no human source) and stored as
polylines in `sentinel/assets/face/contours.npz`. On the GPU (`render.py`)
they sit on a smooth height field, so they turn with the head, and the
expressions warp them (brows lift and tilt, mouth corners curl, the jaw drops).
The eyes and mouth are drawn on top as almond lids, an iris ring with a bright
pupil, and a pair of lip lines that part while talking. An invisible depth mesh
hides the lines behind the nose when the head turns.

To rebuild the lines from the concept image (not kept in the repository):

```bash
python scripts/trace_face_contours.py .cache-gl/face-proposals/3-contour-lines.jpeg
```

## Behaviour

- **Appears when someone stands in front.** A Frigate `person` on
  `track_camera` reports state `present` (weight 55 in `priorities.yaml`, below
  camera alerts, radar and severe weather). Each new visit assembles a new
  face and greets.
- **Follows with its gaze.** The person box's horizontal position turns the
  head and eyes; the eyes lead, the head follows slowly.
- **Speaks.** Text published on MQTT `sentinel/face/say` (plain text, or JSON
  `{"text": "...", "expression": "happy", "hold": 20}`) is typed out as subtitles while the
  mouth follows each letter. Without an explicit expression it is chosen from
  the sentence: apologies → sad, "!"/alerts → surprised, questions/intruders →
  suspicious, "déjame…" → thinking, greetings/confirmations → happy.
  A message also brings the face on screen while it speaks, even with nobody
  in front of the TV; `hold` keeps it there for at least that many seconds,
  until the next message (the voice satellite uses it while Assist thinks).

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
  reveal_seconds: 1.6          # scan-in time when someone arrives
```

Frigate must have detection **enabled** on that camera.

The MQTT topic is `say_topic` in the mqtt service settings
(default `sentinel/face/say`). From Home Assistant, a script can ask an Assist
agent and publish its reply there:

```yaml
alias: Sentinel face
fields:
  texto: {name: Texto, required: true, selector: {text: {}}}
sequence:
  - action: conversation.process
    data:
      agent_id: conversation.openai_conversation
      language: es
      text: "{{ texto }}"
    response_variable: assist
  - action: mqtt.publish
    data:
      topic: sentinel/face/say
      payload: "{{ assist.response.speech.plain.speech }}"
```

### Talking to it

The face can answer by voice through a Wyoming satellite on the Pi. It hears
through the microphone of the camera on top of the TV: ffmpeg reads only the
audio of Frigate's go2rtc restream. Home Assistant listens for the wake word
and runs the Assist pipeline. The satellite publishes each reply to the face
with `scripts/face_say.py` and plays the spoken reply on the TV through HDMI
(the HDMI to composite converter carries the sound; `SENTINEL_VOICE_SND_DEVICE`
picks another ALSA device).

Install on the Pi:

```bash
git clone https://github.com/rhasspy/wyoming-satellite ~/wyoming-satellite
python3 -m venv ~/wyoming-satellite/.venv
~/wyoming-satellite/.venv/bin/pip install -e ~/wyoming-satellite
sudo cp ~/sentinel-crt/scripts/sentinel-voice.service /etc/systemd/system/
sudo systemctl enable --now sentinel-voice
```

Home Assistant finds the satellite through zeroconf (Wyoming Protocol,
port 10700). Give it a pipeline with a wake word: the "Sentinel" pipeline
uses openWakeWord "okay nabu" (easy to say in Spanish), OpenAI and the cloud speech-to-text in
es-AR. Set `SENTINEL_VOICE_GAIN` if the camera microphone is too quiet.
