#!/bin/zsh
set -eu
cd -- "${0:A:h}"
viewer="./local/vendor-software/start-viewer.sh"
if [[ -x "$viewer" ]]; then
  mkdir -p runs/operator
  "$viewer" > runs/operator/viewer-launch.log 2>&1 &
fi
if [[ -f local/vendor-reference/Hand_UI.py ]]; then
  mkdir -p runs/operator
  tools/vendor-viewer/start_reference.sh > runs/operator/reference-launch.log 2>&1 &
fi
workbench_url="http://127.0.0.1:18766"
ready() {
  curl -fsS --max-time 2 "$workbench_url/api/status" | grep -q '18767/vnc.html'
}
if ready 2>/dev/null; then
  open "$workbench_url/bench.html"
  exit 0
fi
if [[ ! -x .venv/bin/python ]]; then
  python3.11 -m venv .venv
  .venv/bin/python -m pip install -r requirements.txt
fi
.venv/bin/python tools/prepare_gripper.py
(
  for attempt in {1..40}; do
    if ready 2>/dev/null; then
      open "$workbench_url/bench.html"
      exit 0
    fi
    sleep 0.5
  done
) &
exec .venv/bin/python -u tools/experiment_console.py
