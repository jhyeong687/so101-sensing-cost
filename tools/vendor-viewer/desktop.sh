#!/bin/sh
# Runs as an ordinary user inside the private viewer guest.
set -eu
export DISPLAY=:44 HOME=/home/viewer XDG_RUNTIME_DIR=/tmp/pxsr-user-runtime
export LIBGL_ALWAYS_SOFTWARE=1 PXSR_BOARD_STATE=/status/virtual-board.json
mkdir -p "$XDG_RUNTIME_DIR"
chmod 700 "$XDG_RUNTIME_DIR"
Xvfb "$DISPLAY" -screen 0 1440x900x24 -nolisten tcp +extension GLX >/tmp/pxsr-x.log 2>&1 &
cleanup() {
    for pid in $(jobs -p); do kill "$pid" 2>/dev/null || true; done
}
trap cleanup EXIT
for t in $(seq 1 30); do xdpyinfo >/dev/null 2>&1 && break; sleep 1; done
xdpyinfo >/dev/null
openbox >/tmp/pxsr-wm.log 2>&1 &
python3 /opt/virtual-board.py --hz 4 --source /feed/selected.json --ready-file "$PXSR_BOARD_STATE" >/tmp/pxsr-board.log 2>&1 &
# The isolated guest only advertises its MuJoCo PTY. Restore the same public
# application's normal saved port, module and connection mode at launch.
python3 - <<'PREFS'
import json
from pathlib import Path
path=Path("/opt/electron/resources/app/config/sensor.json")
try:
    settings=json.loads(path.read_text())
except (OSError,ValueError):
    settings={}
port=settings.setdefault("serialPort",{})
port.update(modeType=5,specification="M3025",port="/tmp/ttyUSB-PXSR-SIM")
path.write_text(json.dumps(settings,ensure_ascii=False))
PREFS
PATH="/opt/sim-bin:$PATH" /opt/electron/pxsr-gen3 --use-gl=angle --use-angle=gl >/tmp/pxsr-vendor.log 2>&1 &
viewer_pid=$!
for t in $(seq 1 90); do
    kill -0 "$viewer_pid"
    xdotool search --onlyvisible --name '^pxsr-gen3$' >/dev/null 2>&1 && break
    sleep 1
done
xdotool search --onlyvisible --name '^pxsr-gen3$' >/dev/null
# Open the simulated port on the pinned 1440x900 v1.0.7 HAND layout.
# Once the application sends its first read let its own handshake finish.
(
    for attempt in $(seq 1 45); do
        sleep 2
        grep -Eq '"reads": [1-9]' "$PXSR_BOARD_STATE" && break
        test -L /tmp/ttyUSB-PXSR-SIM || continue
        xdotool mousemove 1014 140 click 1
    done
) &
x11vnc -display "$DISPLAY" -listen 127.0.0.1 -no6 -rfbport 5900 -forever -shared -nopw -noxdamage -quiet >/tmp/pxsr-vnc.log 2>&1 &
websockify --web /usr/share/novnc 127.0.0.1:6081 127.0.0.1:5900 >/tmp/pxsr-websockify.log 2>&1 &
wait "$viewer_pid"
