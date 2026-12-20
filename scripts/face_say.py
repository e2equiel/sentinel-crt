#!/usr/bin/env python3
"""Publish text (arguments, or stdin) to the face's MQTT topic.

The voice satellite runs this with each Assist reply (``--synthesize-command``),
so the face speaks what Assist answers, and with a fixed text when it hears
the wake word (``--detection-command``). ``--hold N`` keeps the face on
screen for at least N seconds, until the next message. Broker settings come from
``settings/core.yaml`` (``mqtt_host``, ``mqtt_port``, ``mqtt_user``,
``mqtt_password``); the topic is ``say_topic`` in ``settings/services/mqtt.yaml``
or ``sentinel/face/say``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import paho.mqtt.publish as publish
import yaml

ROOT = Path(__file__).resolve().parents[1]


def _yaml(path: Path) -> dict:
    try:
        return yaml.safe_load(path.read_text()) or {}
    except FileNotFoundError:
        return {}


def main() -> int:
    args = sys.argv[1:]
    hold = 0.0
    if len(args) >= 2 and args[0] == "--hold":
        hold, args = float(args[1]), args[2:]
    text = " ".join((" ".join(args) if args else sys.stdin.read()).split())
    if not text:
        return 0
    payload = json.dumps({"text": text, "hold": hold}) if hold else text
    core = _yaml(ROOT / "settings" / "core.yaml")
    mqtt = _yaml(ROOT / "settings" / "services" / "mqtt.yaml")
    topic = (mqtt.get("settings") or mqtt).get("say_topic") or "sentinel/face/say"
    auth = None
    if core.get("mqtt_user"):
        auth = {"username": core["mqtt_user"], "password": core.get("mqtt_password") or ""}
    publish.single(topic, payload, hostname=core.get("mqtt_host", "localhost"),
                   port=int(core.get("mqtt_port", 1883)), auth=auth)
    return 0


if __name__ == "__main__":
    sys.exit(main())
