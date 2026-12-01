"""Materialize an original private PaXini application for the ARM64 Linux guest."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

SETUP_SHA = "d4dc5df8d0c170ba34d3e2dd00a031a6e554ffeabe4f806104ed2987b6ade774"
ELECTRON_SHA = "06f289b28e3f5925a45e0ff565c045b0ae13d96878114171aa4c25cca8bda978"


def verify(path, checksum):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != checksum:
        raise SystemExit(f"Unexpected SHA-256 for {path.name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("installer", type=Path)
    parser.add_argument("electron_zip", type=Path)
    parser.add_argument("output", type=Path, help="New, private destination")
    parser.add_argument("--seven-zip", default="7zz", help="NSIS-capable official 7-Zip executable")
    args = parser.parse_args()
    args.output = args.output.resolve()
    verify(args.installer, SETUP_SHA)
    verify(args.electron_zip, ELECTRON_SHA)
    if args.output.exists():
        raise SystemExit(f"Choose a new staging directory: {args.output}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as scratch:
        temp = Path(scratch)
        desktop = temp / "desktop"
        desktop.mkdir()
        subprocess.run(["unzip", "-q", str(args.electron_zip.resolve()), "-d", str(desktop)], check=True)
        subprocess.run([args.seven_zip, "x", str(args.installer.resolve()), "-o" + str(temp), "$PLUGINSDIR/app-64.7z"], check=True)
        payload = temp / "$PLUGINSDIR/app-64.7z"
        subprocess.run([args.seven_zip, "x", str(payload), "-o" + str(desktop), "resources/app/*"], check=True)
        if not (desktop / "resources/app/dist/index.html").is_file():
            raise SystemExit("The original manufacturer interface was not extracted")
        (desktop / "electron").rename(desktop / "pxsr-gen3")
        shutil.move(str(desktop), str(args.output))
