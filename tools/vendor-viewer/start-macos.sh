#!/bin/sh
# Start only the previously prepared research guest and its loopback tunnel.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ROOT=$(CDPATH= cd -- "$HERE/../.." && pwd)
LOCAL="$ROOT/local/vendor-software"
GUEST=so101-pxsr-sandbox
STATUS="$LOCAL/viewer-status"
URL=http://127.0.0.1:18767/vnc.html
mkdir -p "$LOCAL/sim-feed" "$STATUS"
orbctl start "$GUEST"
guest() { orbctl run -m "$GUEST" -u root -w /root "$@"; }
if ! guest test -x /srv/pxsr-root/opt/electron/pxsr-gen3; then
    echo "Prepare the private manufacturer runtime first. See tools/vendor-viewer/README.md." >&2
    exit 1
fi
guest sh -c 'r=/srv/pxsr-root; for d in dev sys proc; do mountpoint -q "$r/$d" || mount --rbind "/$d" "$r/$d"; done; cat /etc/resolv.conf > "$r/etc/resolv.conf"; chmod -R u+rwX "$r/opt/electron/resources/app/config"'
if ! guest chroot /srv/pxsr-root env DISPLAY=:44 xdotool search --onlyvisible --name '^pxsr-gen3$' >/dev/null 2>&1; then
    guest sh -c 'u=$(id -u viewer); g=$(id -g viewer); systemctl is-active --quiet pxsr-research-desktop || systemd-run --unit=pxsr-research-desktop --collect /usr/sbin/chroot --userspec="$u:$g" /srv/pxsr-root /opt/desktop.sh'
fi
pid=$(cat "$STATUS/sync.pid" 2>/dev/null || true)
if [ -z "$pid" ] || ! ps -p "$pid" -o command= | grep -q 'vendor-viewer/sync_feed.py'; then
    if command -v tmux >/dev/null 2>&1; then
        if ! tmux has-session -t '=so101-paxini-feed' 2>/dev/null; then
            tmux new-session -d -s so101-paxini-feed -c "$ROOT" python3 "$HERE/sync_feed.py" "$LOCAL" "$HOME/OrbStack/$GUEST/srv/pxsr-root"
        fi
        tmux display-message -p -t 'so101-paxini-feed:0.0' '#{pane_pid}' > "$STATUS/sync.pid"
    else
        nohup python3 "$HERE/sync_feed.py" "$LOCAL" "$HOME/OrbStack/$GUEST/srv/pxsr-root" >"$STATUS/sync.log" 2>&1 </dev/null &
        echo $! > "$STATUS/sync.pid"
    fi
fi
for t in $(seq 1 60); do
    if guest sh -c 'ss -ltn | grep -q "127.0.0.1:6081"'; then break; fi
    sleep 1
done
if ! curl -fsS --max-time 2 "$URL" >/dev/null 2>&1; then
    ssh -fN -o BatchMode=yes -o ExitOnForwardFailure=yes -L 127.0.0.1:18767:127.0.0.1:6081 "viewer@$GUEST@orb"
fi
curl -fsS --max-time 5 "$URL" >/dev/null
guest chroot /srv/pxsr-root env DISPLAY=:44 xdotool search --onlyvisible --name '^pxsr-gen3$' >/dev/null
printf '%s\n' "$URL?autoconnect=1&resize=scale&path=websockify"
