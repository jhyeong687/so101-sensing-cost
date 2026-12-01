"""Local operator display. Only MuJoCo receives motion commands."""
import argparse
import base64
from concurrent.futures import Future
from functools import partial
from hashlib import sha256
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
import json
from pathlib import Path
from queue import Empty, Queue
import sys
import tempfile
import time
from threading import Thread
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "environment"))
from pilot import EpisodeKey
from pilot_console import Bench
from experiment_trace import FEED, acquire_writer, capture, log_alignment, publish_pad
from skillbook import Skillbook

VENDOR_PORT = 18767
VENDOR_URL = f"http://127.0.0.1:{VENDOR_PORT}/vnc.html?autoconnect=1&resize=scale&view_only=0&path=websockify"


def vendor_available():
    connection = HTTPConnection("127.0.0.1", VENDOR_PORT, timeout=1)
    try:
        connection.request("GET", "/vnc.html")
        response = connection.getresponse()
        return response.status == 200 and b"novnc" in response.read(4096).lower()
    except OSError:
        return False
    finally:
        connection.close()


def virtual_board_status():
    path = ROOT / "local/vendor-software/viewer-status/virtual-board.json"
    try:
        state = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None
    if state.get("kind") != "simulated-only":
        return None
    return {k: state.get(k) for k in ("kind", "source_mode", "sequence", "sim_t_s", "streaming",
                                      "auto_frames_sent", "reads", "control_requests")}


class Experiment:
    def __init__(self):
        self.bench = self.book = None
        self.last = None
        self.sequence = 0
        self.terminal = False
        self.publish_board = True
        self.replays = {}
        self.sample_streams = {}
    def replay_frame(self, request):
        i = request.get("index")
        trial = request.get("trial", "check")
        files = {"check": "trace.json", "deep": "grasp/trace.json"}
        if trial not in files:
            raise ValueError("Unknown replay")
        if "sample" in request:
            sample = request["sample"]
            if trial not in self.sample_streams:
                self.sample_streams[trial] = json.loads((ROOT/"docs/media/monitor"/(trial+".json")).read_text())
            stream = self.sample_streams[trial]
            if type(sample) is not int or not 0 <= sample < len(stream["rows"]):
                raise ValueError("Unknown tactile sample")
            pads = [[[0.,0.,0.] for _ in range(77)] for _ in range(2)]
            for side, readings in enumerate(stream["rows"][sample]):
                for point, *force in readings:
                    pads[side][point-1]=force
            t=stream["start_s"] + sample/stream["tactile_hz"]
            with acquire_writer():
                publish_pad("replay", sample, t, pads, trial)
            return {"sample":sample,"t":t,"source":"simulation"}
        if trial not in self.replays:
            self.replays[trial] = json.loads((ROOT / "docs/media" / files[trial]).read_text())["frames"]
        frames = self.replays[trial]
        if type(i) is not int or not 0 <= i < len(frames):
            raise ValueError("Unknown replay frame")
        frame = frames[i]
        with acquire_writer():
            publish_pad("replay", i, frame["t"], frame["taxels_xyz_N"], trial)
        return {"index": i, "t": frame["t"], "source": "simulation"}

    def start(self, request):
        sample = request.get("sample", "fixture")
        if sample not in ("fixture", "can", "vial"):
            raise ValueError("Unknown specimen")
        if self.bench is not None and not self.terminal and "sample" not in request:
            return self.last
        self.close()
        parent = ROOT / "runs" / "operator"
        parent.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="session-", dir=parent))
        key = EpisodeKey(2026120101, "thermal_only", "open", sample)
        self.bench = Bench(key, folder, record_tactile=True)
        self.book = Skillbook(self.bench, "C")
        self.sequence, self.terminal = 0, False
        self.sample = sample
        self.publish_board = request.get("publish_board",True) is True
        (folder / "manifest.json").write_text(json.dumps({
            "purpose": "interactive local operator, development only", "real_hardware": False,
            "api_calls": 0, "seed": key.seed, "visibility": key.visibility, "spacing": key.spacing, "sample": sample,
            "geometry": (ROOT / "environment/gripper/profile.txt").read_text().strip(),
            "condition": "C", "goal": self.book.greeting()["goal"]
        }, ensure_ascii=False, indent=2) + "\n")
        return self.snapshot({})

    def step(self, request):
        if self.bench is None or self.terminal:
            raise ValueError("먼저 새 MuJoCo 세션을 열어 주세요.")
        result = self.book.step(request)
        self.sequence += 1
        self.terminal = bool(result.get("terminal"))
        with (self.bench.folder / "turns.jsonl").open("a") as f:
            f.write(json.dumps({"sequence": self.sequence, "request": request, "result": result},
                               allow_nan=False, ensure_ascii=False) + "\n")
        # The private archive retains sensor files. The operator page can inspect the
        # exact observation returned from the skill without exposing local file paths.
        display = {k: v for k, v in result.items() if k != "sensors"}
        display["sensors"] = {}
        for name, reading in result.get("sensors", {}).items():
            obs = dict(reading)
            if "image" in obs:
                png = Path(obs.pop("image")).read_bytes()
                obs["image"] = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
            display["sensors"][name] = obs
        return self.snapshot(display)

    def snapshot(self, feedback):
        self.last=capture(self.bench,self.sample,self.sequence,self.terminal,feedback)
        if self.publish_board:
            publish_pad("live",self.sequence,self.last["t"],self.last["taxels_xyz_N"],self.last["episode"])
        log_alignment(self.bench,self.last)
        return self.last

    def close(self):
        if self.bench is not None:
            self.bench.camera.close()
            self.bench = None


class OperatorHandler(SimpleHTTPRequestHandler):
    def send_json(self, value, status=200):
        data = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def local_origin(self):
        host = self.headers.get("Host", "")
        port = self.server.server_port
        return (host in (f"127.0.0.1:{port}", f"localhost:{port}")
                and self.headers.get("Origin", "http://" + host) == "http://" + host)

    def do_GET(self):
        if self.path == "/api/status?simulation=1":
            self.send_json({"live": True})
        elif self.path == "/api/status":
            self.send_json({"vendor": {"available": vendor_available(), "url": VENDOR_URL,
                                       "virtual_board": virtual_board_status()}, "live": True})
        elif self.path == "/api/experiment":
            try:
                snapshot = json.loads((FEED / "observer.json").read_bytes())
            except (OSError,ValueError):
                snapshot = None
            self.send_json(snapshot)
        elif self.path == "/api/reference":
            path = ROOT / "local/vendor-software/viewer-status/reference.json"
            try:
                reference = json.loads(path.read_bytes())
                if time.time() - reference.get("service_seen_unix_s", 0) > 8:
                    reference = None
                elif reference.get("source_match"):
                    feed = (ROOT / "local/vendor-software/sim-feed/selected.json").read_bytes()
                    reference["source_match"] = sha256(feed).hexdigest() == reference.get("source_sha256")
                    if reference["source_match"]:
                        reference["episode"] = json.loads(feed).get("episode", "check")
            except (OSError, ValueError):
                reference = None
            self.send_json(reference)
        else:
            if self.path == "/":
                self.path = "/bench.html"
            super().do_GET()

    def do_POST(self):
        if not self.local_origin():
            return self.send_json({"error": "Local workbench origin required"}, 403)
        endpoint = urlsplit(self.path).path
        if endpoint not in ("/api/start", "/api/step", "/api/frame"):
            return self.send_json({"error": "Unknown endpoint"}, 404)
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 16384:
                raise ValueError("Expected a JSON command")
            request = json.loads(self.rfile.read(size))
            if not isinstance(request, dict):
                raise ValueError("Expected a JSON object")
            future = Future()
            if endpoint == "/api/frame":
                self.server.commands.put((endpoint,request,future))
                result=future.result()
            else:
                with acquire_writer():
                    self.server.commands.put((endpoint,request,future))
                    result=future.result()
        except (ValueError, KeyError, TypeError, IndexError, OverflowError) as error:
            return self.send_json({"error": str(error)}, 400)
        except Exception as error:
            self.log_error("Experiment failed: %s", error)
            return self.send_json({"error": "MuJoCo session error. See the local console log."}, 500)
        self.send_json(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18766)
    args = parser.parse_args()
    handler = partial(OperatorHandler, directory=str(ROOT / "docs"))
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
        experiment = Experiment()
        server.commands = Queue()
        Thread(target=server.serve_forever, daemon=True).start()
        print(f"MuJoCo × PaXini  http://127.0.0.1:{server.server_port}/bench.html", flush=True)
        try:
            # GLFW rendering stays on the main thread. Idle browser connections
            # and static media requests can be served while the controller moves.
            while True:
                try:
                    endpoint, request, future = server.commands.get(timeout=.5)
                except Empty:
                    continue
                try:
                    if endpoint == "/api/start":
                        result = experiment.start(request)
                    elif endpoint == "/api/frame":
                        result = experiment.replay_frame(request)
                    else:
                        result = experiment.step(request)
                    future.set_result(result)
                except Exception as error:
                    future.set_exception(error)
        except KeyboardInterrupt:
            pass
        finally:
            server.shutdown()
            experiment.close()


if __name__ == "__main__":
    main()
