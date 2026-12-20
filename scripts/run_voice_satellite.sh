#!/bin/bash
# Assist voice satellite for the face.
#
# Reads the microphone of the camera on top of the TV (audio only, through
# Frigate's go2rtc restream) and streams it to Home Assistant, which listens
# for the wake word and runs the Assist pipeline. Each reply text is published
# to the face (scripts/face_say.py), so the face says what Assist answers;
# it says "te escucho" when it hears the wake word and "no te entendí"
# when the pipeline fails (usually no words recognized).
#
# Needs wyoming-satellite in ~/wyoming-satellite/.venv (see docs/modules/face.md).
# Environment overrides:
#   SENTINEL_VOICE_RTSP   camera stream with audio (default: Frigate go2rtc "ingreso")
#   SENTINEL_VOICE_GAIN   microphone volume multiplier (default 4)
#   SENTINEL_VOICE_SND    command that plays the spoken reply (raw 22050 Hz mono s16le; default: discard)
#   SENTINEL_VOICE_PORT   Wyoming port Home Assistant connects to (default 10700)
set -eu

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$HERE")"
RTSP="${SENTINEL_VOICE_RTSP:-rtsp://10.0.0.31:8554/ingreso}"
GAIN="${SENTINEL_VOICE_GAIN:-4}"
PORT="${SENTINEL_VOICE_PORT:-10700}"
PY="${ROOT}/venv/bin/python"
[ -x "$PY" ] || PY=python3

# With no sound output the satellite asks Home Assistant to stop the pipeline
# before text-to-speech, and the reply text never arrives. The TV has no
# speaker on this path, so the audio is thrown away.
SND="${SENTINEL_VOICE_SND:-sh -c 'cat >/dev/null'}"
MIC="ffmpeg -nostdin -loglevel error -rtsp_transport tcp -i ${RTSP} -vn -ac 1 -ar 16000 -f s16le -"

exec "${HOME}/wyoming-satellite/.venv/bin/python" -m wyoming_satellite \
  --name "Sentinel CRT" \
  --uri "tcp://0.0.0.0:${PORT}" \
  --mic-command "${MIC}" \
  --mic-command-rate 16000 --mic-command-width 2 --mic-command-channels 1 \
  --mic-volume-multiplier "${GAIN}" \
  --snd-command "${SND}" \
  --detection-command "${PY} ${HERE}/face_say.py --hold 20 Te escucho" \
  --error-command "${PY} ${HERE}/face_say.py No te entendí" \
  --synthesize-command "${PY} ${HERE}/face_say.py"
