#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
status=local/vendor-software/viewer-status
mkdir -p "$status"
# The caller may select a Python installation that can import the original GUI.
for exe in "${PAXINI_REFERENCE_PYTHON:-}" "$HOME/Documents/paxini-utils/.venv/bin/python" python3; do
    if [ -n "$exe" ] && "$exe" -c 'import tkinter, serial' >/dev/null 2>&1; then
        if [ ! -f local/vendor-reference/Hand_UI.py ]; then
            echo 'Supply the original board example in local/vendor-reference/Hand_UI.py' >&2
            exit 1
        fi
        interpreter=$("$exe" -c 'import sys; print(sys.executable)')
        if command -v tmux >/dev/null 2>&1; then
            if tmux has-session -t '=so101-paxini-reference' 2>/dev/null; then
                echo "Reference reader is already running."
                exit 0
            fi
            tmux new-session -d -s so101-paxini-reference -c "$PWD" "$interpreter" "$PWD/tools/vendor-viewer/board_reference.py"
        elif command -v screen >/dev/null 2>&1; then
            screen -dmS so101-paxini-reference "$interpreter" "$PWD/tools/vendor-viewer/board_reference.py"
        else
            nohup "$interpreter" tools/vendor-viewer/board_reference.py >>"$status/reference.log" 2>&1 </dev/null &
        fi
        echo "Started reference reader (duplicates release the process lock)."
        exit 0
    fi
done
echo 'Set PAXINI_REFERENCE_PYTHON to Python with Tk and pyserial.' >&2
exit 1
