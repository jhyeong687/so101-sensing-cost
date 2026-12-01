"""Run the provided original Hand_UI board decoder on simulation-only serial frames.

The reference parser is imported unchanged. A synthetic connection supplies
the two modules it discovers. Only a new child-created PTY is ever opened.
The wire has no cursor/time field; the bridge acquires from a held immutable
simulation snapshot, checks all point/aggregate bytes, then verifies the source
file was still current. Nothing is delivered to the live research agent.
"""
import argparse
from contextlib import redirect_stdout
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import select
import signal
import struct
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_VENDOR = ROOT / "local/vendor-reference/Hand_UI.py"
DEFAULT_FEED = ROOT / "local/vendor-software/sim-feed/selected.json"
DEFAULT_STATUS = ROOT / "local/vendor-software/viewer-status/reference.json"
VENDOR_SHA = "a447f49a6521ca5711d0b3ea4f21bfe446232190f28d107ebca9da4119813cb0"


def atomically(path, blob):
    tmp = path.with_name(path.name + f".tmp-{os.getpid()}")
    tmp.write_bytes(blob)
    tmp.replace(path)


def vendor_parser(path):
    if hashlib.sha256(path.read_bytes()).hexdigest() != VENDOR_SHA:
        raise ValueError("The local manufacturer's example does not match the audited original")
    spec = importlib.util.spec_from_file_location("provided_hand_reference",path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # GUI construction, vendor serial device enumeration and rendering are irrelevant
    # to a packet decode. Route the parser's human-readable log to the service sink.
    decoder = module.HighSpeedCommBoard.__new__(module.HighSpeedCommBoard)
    decoder.log = lambda unused: None
    decoder.connected_sensors = []
    decoder.distribution_points_cache = {}
    return decoder


def read_n(fd, n):
    data = bytearray()
    deadline = time.monotonic()+2.
    while len(data) < n:
        if not select.select([fd],[],[],max(0.,deadline-time.monotonic()))[0]:
            raise TimeoutError("Virtual reference board timed out")
        data.extend(os.read(fd,n-len(data)))
    return bytes(data)


def command(fd, ref, wire):
    os.write(fd,bytes.fromhex(wire))
    head=read_n(fd,8)
    if head[:2]!=bytes.fromhex("AA55"):
        raise ValueError("Virtual reference board did not return its acknowledgement")
    packet=head+read_n(fd,int.from_bytes(head[6:8],"little")+1)
    response=ref.parse_response_frame(packet)
    if not response:
        raise ValueError("Manufacturer register-response decoder rejected simulated acknowledgement")
    return response["data"]


class Connection:
    def __init__(self,temp,ref):
        self.ref = ref
        self.selected = temp/"source.json"
        self.child = subprocess.Popen([sys.executable,str(ROOT/"environment/paxini_virtual_board.py"),
            "--source",str(self.selected),"--hz","1","--start-delay",".015"],
            stdout=subprocess.PIPE,text=True)
        self.fd = None
        try:
            ready=json.loads(self.child.stdout.readline())
            if ready.get("kind")!="simulated-only" or ready["pid"]!=self.child.pid:
                raise ValueError("No confirmed ephemeral virtual board endpoint")
            self.fd=os.open(ready["pty"],os.O_RDWR|os.O_NOCTTY)
            version=command(self.fd,ref,"55 AA 00 03 00 00 0F 00 EF")
            if not version.startswith(b"MUJOCO-SIM"):
                raise ValueError("Unexpected board identity")
            statuses=command(self.fd,ref,"55 AA 00 03 10 00 04 00 EA")
            counts=command(self.fd,ref,"55 AA 00 03 30 00 44 00 8A")
            for offset, status in enumerate(statuses):
                getattr(ref,f"_parse_addr_{0x10+offset:04X}".lower())(status)
            if len(ref.connected_sensors)!=2 or len(counts)!=68:
                raise ValueError("Unexpected module map")
            for name,slot in zip(ref.connected_sensors,(0,4)):
                n=int.from_bytes(counts[slot*2:slot*2+2],"little")
                if n!=77:
                    raise ValueError("Unexpected taxel count")
                ref.distribution_points_cache[name]=n
            if command(self.fd,ref,"55 AA 00 10 16 00 01 00 03 D7")!=b"\0":
                raise ValueError("Virtual board did not enable both data channels")
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
        self.child.terminate()
        self.child.wait(timeout=3)

    def acquire(self, raw):
        atomically(self.selected,raw)
        if command(self.fd,self.ref,"55 AA 00 10 17 00 01 00 01 D8")!=b"\0":
            raise ValueError("Start not acknowledged")
        head=read_n(self.fd,5)
        size=int.from_bytes(head[3:5],"little")
        if head[:3]!=bytes.fromhex("AA5600") or size!=475:
            raise ValueError("Expected two 237-byte modules plus the board status")
        packet=head+read_n(self.fd,size+1)
        if command(self.fd,self.ref,"55 AA 00 10 17 00 01 00 00 D9")!=b"\0":
            raise ValueError("Stop not acknowledged")
        frame=self.ref.parse_auto_receive_frame(packet)
        if not frame or frame["error_code"]!=0 or frame["frame_len"]!=475:
            raise ValueError("Manufacturer frame parser rejected the simulated frame")
        with open(os.devnull,"w") as sink,redirect_stdout(sink):
            modules=self.ref.parse_auto_receive_force_data(frame["data"])
        if len(modules)!=2 or any(m["total_points"]!=77 for m in modules):
            raise ValueError("Manufacturer module parser returned an unexpected layout")
        return packet, modules


def mirrored(event, raw, wire, modules, frames):
    points = [[p["scaled"] for p in m["distribution_force"]] for m in modules]
    totals = [m["total_force"]["scaled"] for m in modules]
    values = event["taxels_xyz_N"]
    def quant(x, axis):
        return max(0 if axis==2 else -128,min(255 if axis==2 else 127,round(x*10)))/10
    points_expected = [[[quant(v,a) for a,v in enumerate(row)] for row in pad] for pad in values]
    totals_wire = [struct.unpack_from("<hhH",wire,6+i*237) for i in range(2)]
    # Hand_UI's aggregate decoder uses the low byte of each 16-bit word.
    # Our commissioning fixture remains inside its ±12.7/25.5 N decoding range.
    expected_sums = [tuple(max(0 if a==2 else -32768,min(65535 if a==2 else 32767,round(sum(row[a] for row in pad)*10)))
                           for a in range(3)) for pad in values]
    point_ok = all(list(got)==want for side,wants in zip(points,points_expected) for got,want in zip(side,wants))
    aggregate_ok = expected_sums==totals_wire
    agg_ref_matches_wire = all(all(abs(a-b/10)<1e-9 for a,b in zip(output,w)) for output,w in zip(totals,totals_wire))
    return {"source":"vendor-hand-ui-virtual","mode":event["mode"],"sequence":event["sequence"],"t":event["t"],
            "frames_read":frames,"forces_N":points,"totals_N":totals,"source_match":point_ok and aggregate_ok and agg_ref_matches_wire,
            "point_vectors_match":point_ok,"aggregate_bytes_match":aggregate_ok,
            "reference_aggregate_matches_16bit_wire":agg_ref_matches_wire,
            "source_sha256":hashlib.sha256(raw).hexdigest(),"frame_sha256":hashlib.sha256(wire).hexdigest(),
            "frame_bytes":len(wire),"vendor_source_sha256":VENDOR_SHA,"physical_device":False,
            "updated_unix_s":time.time(),"pid":os.getpid()}


def run(args):
    args.status.parent.mkdir(parents=True,exist_ok=True)
    service_lock=(args.status.parent/(args.status.stem+".lock")).open("a+")
    try:
        fcntl.flock(service_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        return
    frames=0
    def invalidate(state, reason=None):
        packet={"source":"vendor-hand-ui-virtual","service_state":state,"source_match":False,
                "source_still_current":False,"pid":os.getpid(),"physical_device":False,
                "frames_read":frames,"service_seen_unix_s":time.time()}
        if reason:
            packet["reason"]=reason
        atomically(args.status,json.dumps(packet).encode()+b"\n")
    def stop(*unused):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,stop)
    invalidate("starting")
    try:
        reference=vendor_parser(args.vendor)
        with tempfile.TemporaryDirectory(prefix="so101-reference-") as temp:
            board=Connection(Path(temp),reference)
            try:
                last, status = None, None
                last_heartbeat=0.
                waiting=False
                while True:
                    try:
                        raw=args.source.read_bytes()
                        event=json.loads(raw)
                        if event.get("source")!="simulation" or event.get("mode") not in ("live","replay"):
                            raise ValueError("Waiting for a simulation cursor")
                        if len(event["taxels_xyz_N"])!=2 or any(len(p)!=77 for p in event["taxels_xyz_N"]):
                            raise ValueError("Incomplete sensor snapshot")
                    except (OSError, ValueError, KeyError, TypeError) as error:
                        if not waiting:
                            invalidate("waiting_for_simulation",str(error))
                        waiting=True
                        last, status=None, None
                        time.sleep(.1)
                        continue
                    waiting=False
                    if raw==last:
                        if time.monotonic()-last_heartbeat>2 and status is not None:
                            status["service_seen_unix_s"]=time.time()
                            atomically(args.status,json.dumps(status,separators=(",",":"),allow_nan=False).encode()+b"\n")
                            last_heartbeat=time.monotonic()
                        time.sleep(.045)
                        continue
                    wire,modules=board.acquire(raw)
                    frames+=1
                    status=mirrored(event,raw,wire,modules,frames)
                    try:
                        current=args.source.read_bytes()==raw
                    except FileNotFoundError:
                        current=False
                    status.update(service_state="ready",service_seen_unix_s=time.time(),source_still_current=current)
                    status["source_match"]=status["source_match"] and current
                    atomically(args.status,json.dumps(status,separators=(",",":"),allow_nan=False).encode()+b"\n")
                    last_heartbeat=time.monotonic()
                    if args.limit and frames>=args.limit:
                        return
                    last=raw
            finally:
                board.close()
    except KeyboardInterrupt:
        invalidate("stopped")
    except Exception as error:
        invalidate("error",str(error))
        raise


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vendor",type=Path,default=DEFAULT_VENDOR)
    parser.add_argument("--source",type=Path,default=DEFAULT_FEED)
    parser.add_argument("--status",type=Path,default=DEFAULT_STATUS)
    parser.add_argument("--limit",type=int,help="Exit after N selected simulation snapshots")
    try:
        run(parser.parse_args())
    except KeyboardInterrupt:
        pass
