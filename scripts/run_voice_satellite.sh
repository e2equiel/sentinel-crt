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
#   SENTINEL_VOICE_SND_DEVICE  ALSA device for the spoken reply (default: first HDMI)
#   SENTINEL_VOICE_SND    whole command that plays it (raw 22050 Hz mono s16le on stdin)
#   SENTINEL_VOICE_PORT   Wyoming port Home Assistant connects to (default 10700)
set -eu

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$HERE")"
RTSP="${SENTINEL_VOICE_RTSP:-rtsp://10.0.0.31:8554/ingreso}"
GAIN="${SENTINEL_VOICE_GAIN:-4}"
PORT="${SENTINEL_VOICE_PORT:-10700}"
PY="${ROOT}/venv/bin/python"
[ -x "$PY" ] || PY=python3

# The spoken reply goes to the TV through HDMI (the HDMI to composite converter
# carries the sound; the 3.5 mm jack is not wired). The HDMI device only takes
# stereo, so ffmpeg converts the satellite's 22050 Hz mono stream.
# Without a sound output the satellite would also stop the pipeline before
# text-to-speech and the reply text would never arrive.
SND_DEVICE="${SENTINEL_VOICE_SND_DEVICE:-hdmi:CARD=vc4hdmi0,DEV=0}"
SND="${SENTINEL_VOICE_SND:-ffmpeg -v error -f s16le -ar 22050 -ac 1 -i - -ac 2 -ar 48000 -f alsa ${SND_DEVICE}}"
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
