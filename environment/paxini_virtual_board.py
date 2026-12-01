"""Local simulated PX-6AX high-speed board over a newly allocated POSIX PTY.

No hardware port argument. Python standard library only, suitable for the Wine
container. Source: simulation-only selected.json or the published trace.json.
Protocol: V1.0.6 §4, register/auto-push subset. No calibration, persistence or
actuator operations. Firmware text explicitly identifies the virtual fixture.
"""
import argparse
import array
import fcntl
import json
import math
import os
from pathlib import Path
import pty
import select
import struct
import time
import termios
import tty

GUI_VERSION = b"MUJOCO-SIM02.12".ljust(16, b"\0")
SLOTS = (0, 4)  # left/right simulated jaws -> thumb/index proximal for HAND-mode transports


def framed(payload):
    return payload + bytes([(-sum(payload)) & 255])


def quant(value, lo, hi):
    return max(lo, min(hi, round(float(value) * 10)))


def force_blocks(pads):
    if len(pads) != 2:
        raise ValueError("Expected two pads")
    result = []
    for pad in pads:
        if len(pad) != 77 or any(len(p) != 3 or not all(math.isfinite(v) for v in p) for p in pad):
            raise ValueError("Expected 77 finite XYZ vectors per pad")
        summed = list(map(sum, zip(*pad)))
        # Simulated aggregate channel derived from the continuous point vectors.
        total = struct.pack("<hhH", quant(summed[0], -32768, 32767), quant(summed[1], -32768, 32767),
                            quant(summed[2], 0, 65535))
        points = b"".join(struct.pack("bbB", quant(x, -128, 127), quant(y, -128, 127), quant(z, 0, 255))
                          for x, y, z in pad)
        result.append((total, points))
    return result


class Source:
    def __init__(self, path):
        self.path = path
        self.stamp = None
        self.start = time.monotonic()
        self.data = None
        self.last = None
        self.blocks = None
        self.mode = "waiting"
        self.sequence = None
        self.t = None

    def sample(self):
        try:
            stat = self.path.stat()
            stamp = stat.st_ino, stat.st_mtime_ns, stat.st_size
            if stamp != self.stamp:
                self.data = json.loads(self.path.read_text())
                self.stamp = stamp
            data = self.data
            if "frames" in data and data.get("kind") == "simulation commissioning fixture":
                i = int((time.monotonic() - self.start) / data["dt_s"]) % len(data["frames"])
                frame, mode, sequence = data["frames"][i], "replay", i
            elif data.get("source") == "simulation" and data.get("mode") in ("replay", "live"):
                frame, mode, sequence = data, data["mode"], data["sequence"]
            else:
                raise ValueError("Unrecognized simulation source")
            key = self.stamp, sequence, mode
            if key != self.last:
                self.blocks = force_blocks(frame["taxels_xyz_N"])
                self.t = float(frame["t"])
                self.last = key
            self.mode, self.sequence = mode, sequence
            return self.blocks
        except (OSError, KeyError, ValueError, TypeError, IndexError, ZeroDivisionError):
            self.mode, self.blocks, self.last = "waiting", None, None
            self.sequence, self.t = None, None
            return None


class Board:
    def __init__(self, source, start_delay):
        self.source = source
        self.start_delay = start_delay
        self.mask = 3
        self.streaming = False
        self.push_after = 0.
        self.reads = 0
        self.writes = 0
        self.last_request = None
        self.pushes = 0

    def payload(self):
        blocks = self.source.sample()
        if blocks is None:
            return None
        return b"".join(part for pair in blocks for bit, part in enumerate(pair) if self.mask & (1 << bit))

    def read(self, address, size):
        regions = [(0, GUI_VERSION), (0x10, bytes([0x11,0,0,0])),
                   (0x16, bytes([self.mask, int(self.streaming)])), (0x23, b"\x00")]
        # CP count region also includes the optional palm slots at 0x0066–0x0073.
        counts = bytearray(68)
        for slot in SLOTS:
            struct.pack_into("<H", counts, slot*2, 77)
        regions.append((0x30, counts))
        blocks = self.source.sample()
        if blocks:
            totals = bytearray(28*6)
            for slot, (agg, _) in zip(SLOTS, blocks):
                totals[slot*6:slot*6+6] = agg
            regions.append((0x500, totals))
            regions.append((0x7000, self.payload()))
        for base, region in regions:
            if region is not None and base <= address and address + size <= base + len(region):
                return bytes(region[address-base:address-base+size])
        return b""

    def handle(self, op, addr, size, value):
        self.last_request = {"op": op, "addr": f"0x{addr:04X}", "size": size}
        if op == 3:
            self.reads += 1
            payload = self.read(addr,size)
        elif op == 0x17:
            # HAND requests the selected module's ASCII product identification.
            # Only the simulation's two populated slots answer this read command.
            valid = (addr == 0 and len(value) == 7 and value[0] * 4 + value[1] in SLOTS
                     and value[2:] == bytes.fromhex("fb 84 17 aa 00"))
            payload = b"SIM PXSR-STDCP03B\0" if valid else b""
        else:
            self.writes += 1
            status = 1
            if addr == 0x16 and value in (b"\x01", b"\x02", b"\x03"):
                self.mask, status = value[0], 0
            elif addr == 0x17 and value in (b"\x00", b"\x01"):
                self.streaming, status = bool(value[0]), 0
                self.push_after = time.monotonic() + self.start_delay
            payload = bytes([status])
        return framed(b"\xaa\x55\0" + struct.pack("<BHH",op,addr,len(payload)) + payload)

    def push(self):
        payload = self.payload()
        if payload is None:
            return b""
        self.pushes += 1
        return framed(b"\xaa\x56\0" + struct.pack("<HB",len(payload)+1,0) + payload)


def consume(rx, board):
    replies = bytearray()
    while True:
        at = rx.find(b"\x55\xaa")
        if at < 0:
            rx[:] = rx[-1:] if rx.endswith(b"\x55") else b""
            break
        del rx[:at]
        if len(rx) < 8:
            break
        op, addr, size = struct.unpack_from("<BHH", rx, 3)
        if rx[2] != 0 or op not in (3,16,0x17) or size > 8192:
            del rx[:1]
            continue
        length = 9 + (size if op in (16,0x17) else 0)
        if len(rx) < length:
            break
        if sum(rx[:length]) & 255:
            del rx[:1]
            continue
        replies += board.handle(op,addr,size,bytes(rx[8:length-1]))
        del rx[:length]
    return replies


def ready(path, status):
    if path:
        tmp = path.with_name(path.name + f".tmp-{os.getpid()}")
        tmp.write_text(json.dumps(status) + "\n")
        tmp.replace(path)


def run(args):
    master, slave = pty.openpty()
    try:
        tty.setraw(slave)
        os.set_blocking(master,False)
        device = os.ttyname(slave)
        source = Source(args.source)
        board = Board(source,args.start_delay)
        rx, tx = bytearray(), bytearray()
        start = time.monotonic()
        last_status = -1.
        received_bytes = 0
        last_rx_prefix = None
        status = {"kind": "simulated-only", "physical_devices_opened": 0, "pid": os.getpid(),
                  "pty": device, "mapping": {"left": "thumb-proximal", "right": "index-proximal"}}
        ready(args.ready_file, status)
        print(json.dumps(status),flush=True)
        while True:
            now = time.monotonic()
            if args.seconds is not None and now-start >= args.seconds:
                break
            if board.streaming and now >= board.push_after and not tx:
                # The native viewer can render slower than the incoming PTY. Do not
                # stack historical force frames behind the one it is about to read.
                unread = array.array("i", [0])
                fcntl.ioctl(slave, termios.FIONREAD, unread)
                if not unread[0]:
                    tx.extend(board.push())
                board.push_after = now + 1/args.hz
            read, write, _ = select.select([master], [master] if tx else [], [], .010)
            if read:
                packet = os.read(master,16384)
                received_bytes += len(packet)
                last_rx_prefix = packet[:16].hex(" ")
                rx.extend(packet)
                tx.extend(consume(rx,board))
            if write and tx:
                try:
                    del tx[:os.write(master,tx)]
                except BlockingIOError:
                    pass
            if now - last_status >= .25:
                source.sample()
                status.update(source_mode=source.mode, sequence=source.sequence, sim_t_s=source.t,
                              streaming=board.streaming, auto_frames_sent=board.pushes, reads=board.reads,
                              control_requests=board.writes, last_request=board.last_request,
                              received_bytes=received_bytes, last_rx_prefix=last_rx_prefix)
                ready(args.ready_file,status)
                last_status = now
    finally:
        os.close(master)
        os.close(slave)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Atomic simulation selected.json or published trace.json")
    parser.add_argument("--ready-file", type=Path, help="Atomic status JSON with new slave PTY for the client")
    parser.add_argument("--hz", type=float, default=10., help="Maximum transport refresh rate, independent of input clock")
    parser.add_argument("--start-delay", type=float, default=.25, help="Delay first push after ACK, 3.3 s for Hand_UI")
    parser.add_argument("--seconds", type=float, help="Optional bounded lifetime for commissioning")
    options = parser.parse_args()
    if (not 0 < options.hz <= 100 or not 0 <= options.start_delay <= 30 or
            options.seconds is not None and not options.seconds > 0):
        parser.error("Invalid timing")
    try:
        run(options)
    except KeyboardInterrupt:
        pass
