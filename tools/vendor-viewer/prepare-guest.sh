#!/bin/sh
# Materialize a fresh, isolated ARM64 OrbStack guest without accessing existing machines.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ROOT=$(CDPATH= cd -- "$HERE/../.." && pwd)
GUEST=so101-pxsr-sandbox
STAGED=${1:?Pass the private directory produced by stage.py}
test -x "$STAGED/pxsr-gen3" && test -f "$STAGED/resources/app/package.json"
if orbctl info "$GUEST" >/dev/null 2>&1; then
    echo "$GUEST already exists. Use start-macos.sh for the commissioned installation." >&2
    exit 1
fi
orbctl create --arch arm64 --user viewer --isolated debian:bookworm "$GUEST"
guest() { orbctl run -m "$GUEST" -u root -w /root "$@"; }
uid=$(orbctl run -m "$GUEST" -u viewer -w /home/viewer id -u)
docker build --platform linux/arm64 --build-arg "VIEWER_UID=$uid" -t so101-pxsr/linux-viewer:arm64 "$HERE"
container=$(docker create --platform linux/arm64 so101-pxsr/linux-viewer:arm64 /bin/true)
trap 'docker rm "$container" >/dev/null' EXIT
guest mkdir -p /srv/pxsr-root
docker export "$container" | guest tar -xf - -C /srv/pxsr-root
guest mkdir -p /srv/pxsr-root/opt/electron /srv/pxsr-root/opt/sim-bin
COPYFILE_DISABLE=1 tar -cf - -C "$STAGED" . | guest tar -xf - -C /srv/pxsr-root/opt/electron
COPYFILE_DISABLE=1 tar -cf - -C "$HERE" desktop.sh sim-bin | guest tar -xf - -C /srv/pxsr-root/opt
cat "$ROOT/environment/paxini_virtual_board.py" | guest sh -c 'cat > /srv/pxsr-root/opt/virtual-board.py'
guest sh -c 'r=/srv/pxsr-root; chown -R root:root "$r/opt"; chmod -R a+rX "$r/opt"; chmod 4755 "$r/opt/electron/chrome-sandbox"; chmod 755 "$r/opt/desktop.sh" "$r/opt/sim-bin/udevadm"; mkdir -p "$r/feed" "$r/status"; chown -R viewer:viewer "$r/feed" "$r/status" "$r/opt/electron/resources/app/config"; chmod -R u+rwX "$r/opt/electron/resources/app/config"'
mkdir -p "$ROOT/local/vendor-software"
if [ ! -e "$ROOT/local/vendor-software/start-viewer.sh" ]; then
    cat > "$ROOT/local/vendor-software/start-viewer.sh" <<'LAUNCHER'
#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec "$here/../../tools/vendor-viewer/start-macos.sh"
LAUNCHER
    chmod +x "$ROOT/local/vendor-software/start-viewer.sh"
fi
"$HERE/start-macos.sh"
