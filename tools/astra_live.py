"""Serve a read-only view of the experiment ledger on localhost."""
import argparse
import fcntl
import json
import os
import re
from functools import lru_cache, partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from study_scope import active_plan
from summarize_astra_study import per_call

FIELDS = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens", "reasoning_output_tokens")
CASE = re.compile(r"[0-9]+-[ABCDE]")
FRAME = re.compile(r"[0-9]+-(rgb_left|rgb_right|wrist_rgb|depth|thermal(?:-crop)?|audio)\.png")


def read_json(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


@lru_cache(maxsize=128)
def ledger(path, mtime):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def records(path):
    try:
        return ledger(path, path.stat().st_mtime_ns)
    except (OSError, ValueError):
        return []


def running(folder, pid):
    try:
        with (folder / "run.lock").open("r") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            return False
    except OSError:
        if pid:
            try:
                os.kill(pid, 0)
                return True
            except OSError:
                pass
    return False


def tactile_snapshot(sensors):
    if not all(key in sensors for key in ("touch_left", "touch_right")):
        return None
    pads = []
    for key in ("touch_left", "touch_right"):
        rows = sensors[key]["xyz_N"]
        if len(rows) != 77:
            raise ValueError("Unexpected tactile geometry")
        pads.append([[i+1,*xyz] for i,xyz in enumerate(rows) if any(xyz)])
    return {"t":sensors["touch_left"]["t_s"],"pads":pads}


def state(group, fallback_pid):
    folder = next((path for path in reversed(group) if (path / "manifest.json").exists()), None)
    if folder is None:
        return {"waiting": True}
    spec = read_json(folder / "manifest.json") or {}
    rows = active_plan(folder, spec) if "plan" in spec else []
    known = []
    latest_frames = {}
    latest_list = []
    latest = None
    tactile = peak_touch = None
    for row in rows:
        name = f'{row["seed"]}-{row["condition"]}'
        case = folder / name
        if not case.is_dir():
            continue
        turns = records(case / "turns.jsonl")
        attempts = records(case / "attempts.jsonl")
        outcome = read_json(case / "result.json")
        usage = {k: sum((t.get("usage") or {}).get(k, 0) for t in turns) for k in FIELDS}
        costs = [per_call(t.get("usage")) for t in turns]
        info = {**row, "case": name, "outcome": outcome, "usage": usage,
                "calls": len(turns), "reported": sum(t.get("usage") is not None for t in turns),
                "estimate": float(sum(v for v in costs if v is not None)) if any(v is not None for v in costs) else None,
                "cost_complete": all(v is not None for v in costs)}
        known.append(info)
        latest = info
        latest_list = []
        latest_frames = {}
        initial = read_json(case / "initial-observation.json") or {}
        tactile = peak_touch = tactile_snapshot(initial.get("sensors", {}))
        for channel, reading in initial.get("sensors", {}).items():
            png = Path(reading.get("image", "")).name
            if FRAME.fullmatch(png):
                latest_frames[channel] = {"url": f"/frame/{name}/{png}", "t": reading["t_s"]}
        for turn in turns:
            action = turn.get("action") or {}
            result = turn["result"]
            sensors = result.get("sensors", {})
            candidate = tactile_snapshot(sensors)
            if candidate is not None:
                tactile = candidate
                def strength(sample):
                    net = [sum(row[3] for row in pad) for pad in sample["pads"]]
                    return min(net), sum(net)
                if peak_touch is None or strength(tactile)>strength(peak_touch):
                    peak_touch = tactile
            for channel, reading in sensors.items():
                png = Path(reading.get("image", "")).name
                if FRAME.fullmatch(png):
                    latest_frames[channel] = {"url": f"/frame/{name}/{png}", "t": reading["t_s"]}
            loads = [sum(x[2] for x in sensors[k]["xyz_N"]) if k in sensors else None
                     for k in ("touch_left", "touch_right")]
            latest_list.append({"index": turn["index"], "skill": action.get("skill"),
                                "action": action, "usage": turn.get("usage"), "loads": loads,
                                "simulation_s": turn["simulation_after_s"], "wall_s": turn["wall_s"],
                                "error": result.get("error") or turn.get("failure"), "channels": list(sensors)})
        info["pending"] = max(0, len(attempts) - len(turns))
        if info["pending"]:
            try:
                info["pending_since"] = (case / "attempts.jsonl").stat().st_mtime
            except OSError:
                pass
    latest_input = None
    if latest and attempts:
        index = attempts[-1]["index"]
        prompt = read_json(folder / latest["case"] / f"prompt-{index:03d}.json")
        if prompt:
            latest_input = {"index": index, "fresh": list(prompt["latest_observation"].get("sensors", {})),
                            "history": sorted({k for turn in prompt["earlier_public_turns"]
                                              for k,v in turn["observation"].get("sensors", {}).items()
                                              if {"attachment","xyz_N","nonzero_index_Fx_Fy_Fz_N"}.intersection(v)})}
    return {"task": spec.get("task", "warm_transfer"), "last_input": latest_input, "name": folder.name, "model": spec.get("model"), "effort": spec.get("reasoning_effort"),
            "decision_timeout_s": spec.get("decision_timeout_s"),
            "engineering": spec.get("engineering"), "running": running(folder, fallback_pid if folder == group[0] else None),
            "planned": len(rows), "episodes": known, "latest": latest,
            "frames": latest_frames, "tactile": tactile, "peak_touch":peak_touch, "turns": latest_list}


def task_overview(folder):
    spec = read_json(folder / "manifest.json")
    latest_activity = 0.
    receipts = input_tokens = output_tokens = terminal = 0
    rows = active_plan(folder, spec)
    conditions = {}
    for row in rows:
        arm = conditions.setdefault(row["condition"], {"planned":0, "started":0, "outcomes":[], "open":0})
        arm["planned"] += 1
        case = folder / f"{row['seed']}-{row['condition']}"
        attempts = case / "attempts.jsonl"
        if not attempts.exists():
            continue
        arm["started"] += 1
        outcome = read_json(case/"result.json")
        if outcome:
            terminal += 1
            arm["outcomes"].append(outcome["outcome"])
        else:
            arm["open"] += 1
        latest_activity = max(latest_activity, attempts.stat().st_mtime)
        for turn in records(case / "turns.jsonl"):
            usage = turn.get("usage")
            if usage:
                receipts += 1
                input_tokens += usage["input_tokens"]
                output_tokens += usage["output_tokens"]
    return dict(name=folder.name, task=spec["task"], planned=len(rows), terminal=terminal, conditions=conditions,
                input_tokens=input_tokens, output_tokens=output_tokens, receipts=receipts,
                running=running(folder, None), latest_activity=latest_activity)


class Monitor(BaseHTTPRequestHandler):
    def __init__(self, *args, group, pid, **kwargs):
        self.group, self.pid = group, pid
        super().__init__(*args, **kwargs)

    def log_message(self, *args):
        pass

    def send(self, content, mime):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/":
            self.send(Path(__file__).with_suffix(".html").read_bytes(), "text/html; charset=utf-8")
        elif path == "/force-field.js":
            self.send((Path(__file__).resolve().parents[1]/"docs/force-field.js").read_bytes(),"text/javascript")
        elif path == "/pad-coordinates":
            source = Path(__file__).resolve().parents[1]/"environment/pxsr_stdcp03b_points.json"
            points = json.loads(source.read_text())["points"]
            self.send(json.dumps([[p[k+"_mm"] for k in "xyz"] for p in points]).encode(),"application/json")
        elif path == "/state":
            runs = {p.name:p for p in self.group if (p/"manifest.json").exists()}
            selected = parse_qs(urlsplit(self.path).query).get("run", [""])[0]
            overview = [task_overview(path) for path in runs.values()]
            if selected not in runs and overview:
                selected = max(overview, key=lambda r: (r["running"], r["latest_activity"]))["name"]
            summary = state([runs[selected]] if selected in runs else [], self.pid)
            summary["runs"] = overview
            self.send(json.dumps(summary, ensure_ascii=False, allow_nan=False).encode(),
                      "application/json; charset=utf-8")
        else:
            parts = path.removeprefix("/frame/").split("/")
            if path.startswith("/frame/") and len(parts) == 2 and CASE.fullmatch(parts[0]) and FRAME.fullmatch(parts[1]):
                for folder in reversed(self.group):
                    file = folder / parts[0] / "observations" / parts[1]
                    if file.is_file():
                        self.send(file.read_bytes(), "image/png")
                        return
            self.send_error(404)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--runner-pid", type=int)
    parser.add_argument("--port", type=int, default=18765)
    args = parser.parse_args()
    handler = partial(Monitor, group=[p.resolve() for p in args.runs], pid=args.runner_pid)
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
        print(f"http://localhost:{server.server_port}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
