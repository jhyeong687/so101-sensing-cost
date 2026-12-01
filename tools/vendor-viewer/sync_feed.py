"""Mirror the selected simulation frame and the virtual-board status across the private guest."""
import argparse
import json
from pathlib import Path
import time


def copy_if_changed(source, target, key, value):
    if not source.is_file():
        return
    packet = source.read_bytes()
    if json.loads(packet).get(key) != value:
        return
    if target.is_file() and target.read_bytes() == packet:
        return
    temporary = target.with_suffix(".sync-tmp")
    temporary.write_bytes(packet)
    temporary.replace(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("local", type=Path)
    parser.add_argument("guest", type=Path)
    args = parser.parse_args()
    while True:
        try:
            copy_if_changed(args.local / "sim-feed/selected.json", args.guest / "feed/selected.json", "source", "simulation")
            copy_if_changed(args.guest / "status/virtual-board.json", args.local / "viewer-status/virtual-board.json", "kind", "simulated-only")
        except (OSError, ValueError):
            pass
        time.sleep(0.15)
