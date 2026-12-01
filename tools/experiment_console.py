"""Local operator display. Only MuJoCo receives motion commands."""
import argparse
import base64
from concurrent.futures import Future
from functools import partial
from hashlib import sha256
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from io import BytesIO
import json
from pathlib import Path
from queue import Empty, Queue
import sys
import tempfile
import time
from threading import Thread
from urllib.parse import urlsplit

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "environment"))
from pilot import EpisodeKey
from pilot_console import Bench
from sensors import read_taxels
from skillbook import Skillbook
from bench_capture import colorize, DEPTH_RAMP, THERMAL_SCALE, THERMAL_RAMP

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


def image_url(values, fmt="JPEG"):
    encoded = BytesIO()
    Image.fromarray(values).save(encoded, format=fmt, quality=85)
    return "data:image/" + fmt.lower() + ";base64," + base64.b64encode(encoded.getvalue()).decode("ascii")


class Experiment:
    def __init__(self):
        self.bench = self.book = None
        self.last = None
        self.sequence = 0
        self.terminal = False
        self.replay = json.loads((ROOT / "docs/media/trace.json").read_text())["frames"]
        self.feed = ROOT / "local/vendor-software/sim-feed"
        self.feed.mkdir(parents=True, exist_ok=True)

    def publish(self, mode, sequence, t, forces):
        packet = {"source": "simulation", "mode": mode, "sequence": sequence,
                  "t": t, "taxels_xyz_N": forces}
        temporary = self.feed / "selected.tmp"
        temporary.write_text(json.dumps(packet, allow_nan=False, separators=(",", ":")))
        temporary.replace(self.feed / "selected.json")

    def replay_frame(self, request):
        i = request.get("index")
        if type(i) is not int or not 0 <= i < len(self.replay):
            raise ValueError("Unknown replay frame")
        frame = self.replay[i]
        self.publish("replay", i, frame["t"], frame["taxels_xyz_N"])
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
        self.bench = Bench(key, folder)
        self.book = Skillbook(self.bench, "C")
        self.sequence, self.terminal = 0, False
        self.sample = sample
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
        robot = self.bench.robot_state()
        rgb, depth = self.bench.camera.read(self.bench.data)
        forces = read_taxels(self.bench.model, self.bench.data)
        at = self.bench.steps % len(self.bench.ring)
        audio = np.concatenate((self.bench.ring[at:], self.bench.ring[:at])).ravel()
        heat = self.bench.last_thermal
        operator = {"sample": self.sample, "thermal_t_s": float(self.bench.thermal_t),
                    "depth_scale_m": [.195, 2.], "depth_valid_pct": round(float(np.isfinite(depth).mean()*100.), 2),
                    "thermal_image": image_url(colorize(heat, THERMAL_SCALE, THERMAL_RAMP), "PNG"),
                    "thermal_range_C": [float(np.min(heat)), float(np.max(heat))],
                    "audio_rms_dbfs": round(float(20 * np.log10(max(float(np.sqrt(np.mean(audio**2))), 1e-8))), 3),
                    "waveform": [round(float(np.max(abs(block))), 5) for block in np.array_split(audio, 64)],
                    "shell": self.bench.shell.telemetry(self.bench.data) if self.sample == "can" else None}
        self.last = {"source": "mujoco-local", "sequence": self.sequence, "terminal": self.terminal,
                     "robot": robot, "t": robot["sim_t_s"], "feedback": feedback, "operator": operator,
                     "sensors": {cam: image_url(im) for cam, im in rgb.items()},
                     "taxels_xyz_N": forces.round(5).tolist(), "taxels_N": forces[:, :, 2].round(5).tolist(),
                     "normal_N": forces[:, :, 2].sum(axis=1).round(5).tolist()}
        self.last["sensors"]["depth"] = image_url(colorize(depth, [.195, 2.], DEPTH_RAMP, invalid=(0, 0, 0)), "PNG")
        self.publish("live", self.sequence, robot["sim_t_s"], self.last["taxels_xyz_N"])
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
        if self.path == "/api/status":
            self.send_json({"vendor": {"available": vendor_available(), "url": VENDOR_URL,
                                       "virtual_board": virtual_board_status()}, "live": True})
        elif self.path == "/api/reference":
            path = ROOT / "local/vendor-software/viewer-status/reference.json"
            try:
                reference = json.loads(path.read_bytes())
                if time.time() - reference.get("service_seen_unix_s", 0) > 8:
                    reference = None
                elif reference.get("source_match"):
                    feed = ROOT / "local/vendor-software/sim-feed/selected.json"
                    reference["source_match"] = sha256(feed.read_bytes()).hexdigest() == reference.get("source_sha256")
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
            self.server.commands.put((endpoint, request, future))
            result = future.result()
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
