#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
VENV_DIR="${APP_DIR}/venv"
PYTHON_BIN="${VENV_DIR}/bin/python"
APP_ENTRY="${APP_DIR}/sentinel_crt.py"

export SDL_VIDEODRIVER="x11"
# The Pi's V3D driver only offers OpenGL ES 3.1 (desktop GL fails with GLXBadFBConfig).
if grep -qi "raspberry pi" /proc/device-tree/model 2>/dev/null; then
    export SENTINEL_GL_ES="${SENTINEL_GL_ES:-1}"
fi
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"

# With the KMS driver X picks the converter's "preferred" mode (1024x768).
# Force the CRT mode on every connected HDMI output and full-range RGB.
if command -v xrandr >/dev/null 2>&1; then
    for out in $(xrandr | awk '/ connected/{print $1}'); do
        xrandr --output "${out}" --mode 640x480 --pos 0x0 --set "Broadcast RGB" "Full" || true
    done
    xset s off -dpms s noblank 2>/dev/null || true
fi

cd "${APP_DIR}"
exec "${PYTHON_BIN}" "${APP_ENTRY}" --fullscreen
