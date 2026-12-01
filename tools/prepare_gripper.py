"""Install local R4 visuals or build a lightweight, independently drawn public schematic."""
import argparse
import hashlib
import math
import os
from pathlib import Path
import struct
import tempfile

DEST = Path(__file__).resolve().parents[1] / "environment" / "gripper"
HASH = {
    "left_rack": "fce59f701b7b39627a9ce73519e01117aecb7476edd267952277b4d980904403",
    "right_rack": "22a19451d78667aec6a57118f849dcd286a99897d91d58eeb66c3b2b4585b0de",
    "rail": "c91c0f349e60b41f01a9688e5a22242d74799d5390a8cc235d72191351fb744f",
    "support": "02e45f91cac987991636e31011b2f509f0a8bc4f1c97e57e7fb899847a7621fb",
    "servo_plate": "9e8135cb83a75a2464f0a7173417d0df38c3c20a7722dadbcebb2208fd241911",
    "pinion": "72e12d8f0241640998b1f749e4f340d3a33f6b098d019fb5d97ebe98f2a3edaa",
}


def prism(x0, x1, yz):
    """Extrude a convex polygon, using millimeters as the drafting unit."""
    faces = []
    a = [(x0, y, z) for y, z in yz]
    b = [(x1, y, z) for y, z in yz]
    for i in range(1, len(yz) - 1):
        faces.extend([(a[0], a[i + 1], a[i]), (b[0], b[i], b[i + 1])])
    for i in range(len(yz)):
        j = (i + 1) % len(yz)
        faces.extend([(a[i], a[j], b[j]), (a[i], b[j], b[i])])
    return faces


def box(x0, x1, y0, y1, z0, z1):
    return prism(x0, x1, [(y0, z0), (y1, z0), (y1, z1), (y0, z1)])


def schematic():
    left = box(-57, 3, -10, -5, 13, 20)
    left += prism(-54, -49, [(-75, -12), (-14, -22), (-9, -18), (-9, 19), (-40, 19), (-75, 11)])
    left += prism(-64.4, -54, [(-36, -17), (-14, -21), (-11, 19), (-32, 19)])
    # An open frame makes the connector window and orientation of the outer jaw legible.
    left += box(-59, -54, -66, -43, -10, -7) + box(-59, -54, -66, -43, 7, 10)
    left += box(-59, -54, -66, -63, -7, 7) + box(-59, -54, -46, -43, -7, 7)
    for x in range(-48, 3, 4):
        left += box(x, x + 2, -10, -5, 10, 13)
    right = [tuple((-x, y, -z) for x, y, z in face) for face in left]
    rail = box(-62, 62, -8, 2, -31, -24) + box(-62, 62, -8, 2, 24, 31)
    rail += box(-62, -57, -8, 2, -24, 24) + box(57, 62, -8, 2, -24, 24)
    support = box(-18, -12, 14, 40, -14, 86) + box(32, 38, 14, 40, -14, 86)
    support += box(-12, 32, 34, 40, -14, 14)
    plate = box(-18, 39, 42, 51, -15, 15)
    gear = []
    for i in range(16):
        ang = 2 * math.pi * i / 16
        sector = [(0, 0)] + [
            (radius * math.cos(ang + u * 2 * math.pi / 16),
             radius * math.sin(ang + u * 2 * math.pi / 16))
            for radius, u in [(9, 0), (11.5, .25), (11.5, .65), (9, 1)]
        ]
        for face in prism(-9, -3, sector):
            gear.append(tuple((y, x, -z) for x, y, z in face))
    return dict(left_rack=left, right_rack=right, rail=rail, support=support, servo_plate=plate, pinion=gear)


def stl_bytes(faces):
    data = bytearray(b"SO101 observation-cost schematic".ljust(80, b"\0"))
    data += struct.pack("<I", len(faces))
    for face in faces:
        data += struct.pack("<12fH", 0, 0, 0, *(value / 1000 for point in face for value in point), 0)
    return data


def install(cad_dir):
    DEST.mkdir(parents=True, exist_ok=True)
    if cad_dir:
        files = {name: (cad_dir / (name + ".stl")).read_bytes() for name in HASH}
        for name, payload in files.items():
            if hashlib.sha256(payload).hexdigest() != HASH[name]:
                raise ValueError(f"{name}.stl does not match the aligned, meter-scale R4 export.")
        profile = "r4-cad"
    else:
        if all((DEST / (name + ".stl")).exists() for name in HASH):
            profile_file = DEST / "profile.txt"
            if profile_file.exists() and profile_file.read_text().strip() in {"public-schematic", "r4-cad"}:
                print("Gripper already prepared:", profile_file.read_text().strip())
                return
            raise ValueError("Existing gripper meshes lack a valid profile. Supply the aligned --cad-dir to verify and install them.")
        files = {name: stl_bytes(faces) for name, faces in schematic().items()}
        profile = "public-schematic"
    with tempfile.TemporaryDirectory(dir=DEST.parent) as stage:
        staging = Path(stage)
        for name, payload in files.items():
            (staging / (name + ".stl")).write_bytes(payload)
        (staging / "profile.txt").write_text(profile + "\n")
        for path in staging.iterdir():
            os.replace(path, DEST / path.name)
    print("Gripper prepared:", profile)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cad-dir", type=Path, help="Directory containing the six aligned R4 STL exports")
    install(parser.parse_args().cad_dir)
