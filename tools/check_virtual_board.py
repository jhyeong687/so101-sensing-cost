"""Exercise only a fresh child-created PTY with the public MuJoCo replay."""
import json
import os
from pathlib import Path
import select
import struct
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "environment"))
from paxini_payload import decode_pad


def read_n(fd, count, timeout=1.):
    result = bytearray()
    deadline = time.monotonic() + timeout
    while len(result) < count:
        if not select.select([fd], [], [], max(0, deadline-time.monotonic()))[0]:
            raise RuntimeError("Incomplete simulated frame")
        result.extend(os.read(fd, count-len(result)))
    return result


def response(fd, request_hex, expected_bytes):
    os.write(fd, bytes.fromhex(request_hex))
    head = read_n(fd,8)
    assert head[:2] == b"\xaaU"
    n = int.from_bytes(head[6:8],"little")
    tail = read_n(fd,n+1)
    assert (sum(head)+sum(tail)) % 256 == 0 and tail[:-1] == expected_bytes


def main():
    replay = json.loads((ROOT / "docs/media/trace.json").read_text())
    contact = next(f for f in replay["frames"] if f["t"] == 2.)
    with tempfile.TemporaryDirectory() as temp:
        source = Path(temp) / "selected.json"
        source.write_text(json.dumps(dict(contact, source="simulation", mode="live", sequence=19)))
        command = [sys.executable,str(ROOT / "environment/paxini_virtual_board.py"), "--source",str(source),
                   "--start-delay",".03","--hz","4","--seconds","5"]
        proc = subprocess.Popen(command, stdout=subprocess.PIPE, text=True)
        try:
            status = json.loads(proc.stdout.readline())
            assert status["kind"] == "simulated-only" and status["pid"] == proc.pid
            fd = os.open(status["pty"], os.O_RDWR | os.O_NOCTTY)
            try:
                response(fd,"55 AA 00 03 00 00 0F 00 EF", b"MUJOCO-SIM-1.0 ")
                response(fd,"55 AA 00 03 00 00 10 00 EE", b"MUJOCO-SIM-1.0 \x00")
                response(fd,"55 AA 00 03 10 00 04 00 EA", bytes([0x11,0,0,0]))
                counts = struct.pack("<28H", *[77 if i in (0,4) else 0 for i in range(28)])
                response(fd,"55 AA 00 03 30 00 38 00 96",counts)
                response(fd,"55 AA 00 03 30 00 44 00 8A",counts+bytes(12))
                response(fd,"55 AA 00 10 16 00 01 00 03 D7",b"\0")
                response(fd,"55 AA 00 10 17 00 01 00 01 D8",b"\0")
                for phase in ("live","replay"):
                    frame = read_n(fd,481)
                    assert frame[:6] == bytes.fromhex("AA 56 00 DB 01 00") and sum(frame) % 256 == 0
                    for side in range(2):
                        start = 6+237*side
                        values = decode_pad(frame[start+6:start+237])
                        expected = [tuple(round(v*10)/10 for v in xyz) for xyz in contact["taxels_xyz_N"][side]]
                        assert values == expected
                    if phase == "live":
                        contact = replay["frames"][0]
                        tmp = source.with_suffix(".tmp")
                        tmp.write_text(json.dumps(dict(contact, source="simulation", mode="replay", sequence=20)))
                        tmp.replace(source)
                response(fd,"55 AA 00 10 17 00 01 00 00 D9",b"\0")
                assert not select.select([fd],[],[],.3)[0]
            finally:
                os.close(fd)
        finally:
            proc.terminate()
            proc.wait(timeout=3)
    print("Virtual PTY: V1.0.6 version/status/module counts, data type, enable/disable, 481-byte LRC and all 308 vectors over two updates passed.")


if __name__ == "__main__":
    main()
