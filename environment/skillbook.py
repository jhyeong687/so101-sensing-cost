"""Run one SO-ARM101 skill per decision. All action choices come from the caller."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

from PIL import Image

from lab_tasks import PULSE_PROFILES, TASKS, THERMAL_ROI
from pilot import EpisodeKey, GOAL, LEGEND, SPACING, VISIBILITY
from pilot_console import Bench, CHANNELS

OBSERVATIONS = {
    "look_left": ["rgb_left"], "look_right": ["rgb_right"], "look_wrist": ["wrist_rgb"],
    "measure_depth": ["depth"], "sense_heat": ["thermal"],
    "feel_contact": ["touch_left", "touch_right"], "listen": ["audio"],
}
ACTIONS = ["move", "set_grip", "finish", "give_up"]
ALL = list(CHANNELS)


class Skillbook:
    def __init__(self, bench, condition, task=None, heat_timing="event", select_heat_detail=False):
        self.bench, self.condition = bench, condition
        self.task = task
        self.heat_timing = heat_timing
        self.select_heat_detail = select_heat_detail
        self.kit = None
        self.memory = []

    def greeting(self):
        menu = [*OBSERVATIONS, *ACTIONS]
        packet = {"goal": GOAL, "indicator_legend": LEGEND, "skills": menu,
                  "handling_rule": "용기를 원래 모양 그대로 놓는다.",
                  "rule": "Choose one skill per response.", "robot": self.bench.robot_state(),
                  "equipment": self.bench.equipment(),
                  "commands": {"move": {"xyz_m": "required XYZ pad midpoint in robot base",
                                        "tilt_deg": "optional tilt from vertical, default 0",
                                        "roll_deg": "optional wrist roll angle, default -87.2"},
                               "set_grip": {"gap_mm": "pad crown separation, 10.414 to 82.414"},
                               "observations": OBSERVATIONS,
                               "finish": "declare the final goal complete", "give_up": "end unsuccessfully"}}
        if self.task:
            packet["goal"], packet["fixture"] = TASKS[self.task]
            packet.pop("indicator_legend")
            packet.pop("handling_rule")
        if self.task == "thermal_window":
            timing = "Optional at_s returns a new thermal frame at an absolute future multiple of 0.25 s up to 12 s."
            if self.heat_timing == "event":
                timing += " Optionally give roi_at_least_C to return the first new central ROI reading at or above that temperature, or the frame at at_s if it never occurs."
            if self.select_heat_detail and self.condition in ("C", "D", "E"):
                timing += " Optional detail can be full (32x24) or cup_roi (the original central 4x4 pixels). Both report the same central median."
            elif self.select_heat_detail:
                timing += " The full camera packet includes the cup ROI for both full and cup_roi requests."
            packet["commands"]["sense_heat"] = timing
        if self.condition == "A":
            packet["initial"] = self.bench.execute({"op": "observe", "sensors": ALL})
        if self.condition == "B":
            packet["first_request"] = {"skill": "select_kit", "choices_from": list(OBSERVATIONS)}
        if self.condition == "D":
            packet["memory"] = "Optional valid_facts list replaces retained facts, up to 1200 characters total. Include evidence, time, and when to check again."
        if self.condition == "E":
            packet["commands"]["observe_after"] = (
                "On move or set_grip, optionally list sensing skill names here to receive "
                "those sensors at motion completion. A separate sensing command remains available."
            )
        return packet

    def step(self, req):
        if not isinstance(req, dict) or not isinstance(req.get("skill"), str):
            raise ValueError("Expected an object with a single skill name")
        name = req["skill"]
        allowed = {"skill"}
        if name == "select_kit":
            allowed.add("choices")
        if name == "move":
            allowed.update(("xyz_m", "tilt_deg", "roll_deg"))
        if name == "set_grip":
            allowed.add("gap_mm")
        if self.condition == "E" and name in ("move", "set_grip"):
            allowed.add("observe_after")
        if self.task == "thermal_window" and name == "sense_heat":
            allowed.add("at_s")
            if self.heat_timing == "event":
                allowed.add("roi_at_least_C")
            if self.select_heat_detail:
                allowed.add("detail")
        memory = self.memory
        if self.condition == "D":
            allowed.add("valid_facts")
            memory = req.get("valid_facts", self.memory)
            if (not isinstance(memory, list) or any(not isinstance(fact, str) for fact in memory)
                    or sum(map(len, memory)) > 1200):
                raise ValueError("valid_facts must be a list of short evidence-based facts (1200 chars total)")
        if not set(req).issubset(allowed):
            raise ValueError("Combine no other skill or parameters with this request")
        if "detail" in req and req["detail"] not in ("full", "cup_roi"):
            raise ValueError("Choose full or cup_roi thermal detail")
        if self.condition == "B" and self.kit is None:
            choices = req.get("choices")
            if name != "select_kit" or not isinstance(choices, list) or not choices:
                raise ValueError("Choose one nonempty fixed sensor kit first")
            if any(not isinstance(k, str) or k not in OBSERVATIONS for k in choices):
                raise ValueError("Unknown choice for fixed kit")
            self.kit = list(dict.fromkeys(choices))
            channels = [s for k in self.kit for s in OBSERVATIONS[k]]
            return self.bench.execute({"op": "observe", "sensors": channels})
        if name not in (*OBSERVATIONS, *ACTIONS):
            raise ValueError("Unknown or unavailable skill")
        if name in ("finish", "give_up"):
            return self.bench.execute({"op": name})
        if self.kit and name in OBSERVATIONS and name not in self.kit:
            raise ValueError("Requested observation is outside the fixed kit")
        channels = list(OBSERVATIONS.get(name, []))
        if "observe_after" in req:
            choices = req["observe_after"]
            if not isinstance(choices, list) or any(
                not isinstance(k, str) or k not in OBSERVATIONS for k in choices
            ):
                raise ValueError("observe_after must list available sensing skills")
            channels = [channel for k in dict.fromkeys(choices) for channel in OBSERVATIONS[k]]
        if self.condition == "A":
            channels = ALL
        elif self.condition == "B":
            channels = [s for k in self.kit for s in OBSERVATIONS[k]]
        cmd = {"op": "observe" if name in OBSERVATIONS else "act", "sensors": channels}
        if name == "move":
            cmd["xyz_m"] = req["xyz_m"]
            for key in ("tilt_deg", "roll_deg"):
                if key in req:
                    cmd[key] = req[key]
        if name == "set_grip":
            cmd["gap_mm"] = req["gap_mm"]
        if "at_s" in req:
            packet = self.bench.scheduled_heat(channels, req["at_s"], req.get("roi_at_least_C"))
        elif "roi_at_least_C" in req:
            raise ValueError("Choose an at_s deadline for the thermal trigger")
        else:
            packet = self.bench.execute(cmd)
        if req.get("detail") == "cup_roi" and self.condition in ("C", "D", "E"):
            heat = packet["sensors"]["thermal"]
            source = Path(heat["image"])
            cropped = source.with_stem(source.stem + "-crop")
            rows, cols = THERMAL_ROI
            with Image.open(source) as frame:
                heat["parent_size_px"] = list(frame.size)
                frame.crop((cols.start, rows.start, cols.stop, rows.stop)).save(cropped)
            heat.update(image=str(cropped), crop_origin_xy_px=[cols.start, rows.start])
        if self.condition == "D":
            self.memory = memory
            packet["valid_facts"] = memory
        return packet


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--condition", choices=list("ABCDE"), default="C")
    parser.add_argument("--seed", type=int, default=20261201)
    parser.add_argument("--visibility", choices=VISIBILITY, default=VISIBILITY[0])
    parser.add_argument("--sample", choices=("fixture", "can", "vial"), default="fixture")
    parser.add_argument("--task", choices=tuple(TASKS), help="Select an instrumented laboratory fixture")
    parser.add_argument("--thermal-profile", choices=("warming", "below", *PULSE_PROFILES),
                        help="Researcher-only thermal condition for the same paper test")
    parser.add_argument("--heat-timing", choices=("timer", "event"), default="event")
    parser.add_argument("--select-heat-detail", action="store_true")
    parser.add_argument("--spacing", choices=SPACING, default="open")
    parser.add_argument("--output-root", type=Path, default=Path("runs"))
    parser.add_argument("--monitor",action="store_true",help="Record operator-only 100 Hz tactile data and synchronized MuJoCo snapshots")
    parser.add_argument("--paxini-monitor",action="store_true",help="Publish synchronized researcher-only frames and drive the local virtual board")
    args = parser.parse_args()
    key = EpisodeKey(args.seed, args.visibility, args.spacing, args.sample)
    args.output_root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="episode-", dir=args.output_root)).resolve()
    monitor=args.monitor or args.paxini_monitor
    profile = args.thermal_profile or ("early_hot" if args.task == "thermal_window" else "warming")
    bench = Bench(key, folder, record_tactile=monitor,task=args.task,thermal_profile=profile)
    writer = None
    try:
        if monitor:
            from experiment_trace import FEED, acquire_writer, atomic_json, capture, log_alignment, publish_pad
            writer=acquire_writer()
            print("Operator monitor: http://127.0.0.1:18766/bench.html?follow=1",file=sys.stderr,flush=True)
        book = Skillbook(bench, args.condition, args.task, args.heat_timing, args.select_heat_detail)
        # Stored for the researcher; never sent in the greeting or a sensor packet.
        geometry_profile = (Path(__file__).resolve().parent / "gripper" / "profile.txt").read_text().strip()
        (folder / "manifest.json").write_text(json.dumps({
            "seed": args.seed, "visibility": args.visibility, "spacing": args.spacing,
            "condition": args.condition, "geometry_profile": geometry_profile,
                "purpose": "local skillbook session", "sample": args.task or args.sample, "api_calls": 0,
                "thermal_profile": profile if args.task in ("thermal_strip", "thermal_window") else None,
                "heat_timing": args.heat_timing if args.task == "thermal_window" else None,
                "select_heat_detail": args.select_heat_detail if args.task == "thermal_window" else False,
        }, indent=2) + "\n")
        with (folder / "turns.jsonl").open("x") as log:
            turn=0
            def emit(request, result):
                nonlocal turn
                if writer and "error" not in result:
                    frame=capture(bench,args.sample,turn,bool(result.get("terminal")),{"skill":request.get("skill") if request else None})
                    log_alignment(bench,frame)
                    atomic_json(folder/"operator"/f"{turn:05d}.json",frame)
                    if args.paxini_monitor:
                        publish_pad("live",turn,frame["t"],frame["taxels_xyz_N"],frame["episode"])
                    atomic_json(FEED/"observer.json",frame)
                    turn+=1
                log.write(json.dumps({"request": request, "result": result}, ensure_ascii=False, allow_nan=False) + "\n")
                log.flush()
                print(json.dumps(result, ensure_ascii=False, allow_nan=False), flush=True)
            emit(None, book.greeting())
            for line in sys.stdin:
                req = None
                try:
                    req = json.loads(line)
                    result = book.step(req)
                except (ValueError, TypeError, KeyError) as error:
                    result = {"error": str(error)}
                emit(req, result)
                if result.get("terminal"):
                    break
    finally:
        if writer:
            writer.close()
        bench.camera.close()


if __name__ == "__main__":
    main()
