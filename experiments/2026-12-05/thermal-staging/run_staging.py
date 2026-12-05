"""Post-hoc paired geometry experiment. Control uses only measured cup ROI and the simulation clock."""
import argparse
import csv
import hashlib
import json
import math
import random
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from calibrate import HERE, Bench, Skillbook, ThermalKey, move, pick, measure
from lab_tasks import THRESHOLD_C, WINDOW_S, PULSE_PROFILES
from sensors import read_taxels

POSES = {"original_side": (.174, -.057, .063, -13),
         "center_hover": (.204, -.029, .034, -4),
         "offset_low": (.175, -.029, .036, -4)}
DEV_SEED = 2026165101


def prepare(bench, book, position):
    book.greeting()
    pick(book)
    state = hashlib.sha256(bench.data.qpos.tobytes()+bench.data.qvel.tobytes()).hexdigest()
    move(book, *POSES[position])
    return state


def dip(book, position):
    if position == "original_side":
        move(book, .204, -.029, .063, -13)
    move(book, .204, -.029, .021, -4)
    for _ in range(3):
        book.step({"skill": "feel_contact"})
    move(book, .204, -.029, .063, -13)


def development(position):
    with tempfile.TemporaryDirectory() as tmp:
        key = ThermalKey(DEV_SEED, "late_near")
        bench = Bench(key, Path(tmp), task=key.task, thermal_profile=key.thermal_profile)
        try:
            book = Skillbook(bench, "C", key.task, "event")
            prepare(bench, book, position)
            ready = bench.steps / bench.hz
            bench.advance(bench.hz//2)
            geometry = measure(bench)
            command_s = bench.steps/bench.hz
            prewet = bench.lab.first_wet_s
            # Geometric travel check only; this deliberately bypasses the heat policy on a development scene.
            dip(book, position)
            wet = bench.lab.first_wet_s
            return {"position": position, "ready_s": ready, "ever_wet_before_command": prewet is not None,
                    "forced_command_to_wet_s": None if wet is None else round(wet-command_s, 6),
                    "longest_dip_s": bench.lab.longest_dip_s, **geometry}
        finally:
            bench.camera.close()


def assignment(start):
    rng = random.Random(2026165200)
    rows = []
    for i, profile in enumerate(PULSE_PROFILES):
        for j in range(3):
            seed = 2026165200 + 100*i + j
            variants = [(position, delay) for position in POSES for delay in (0., .5)]
            rng.shuffle(variants)
            for position, delay in variants:
                rows.append({"id":len(rows)+1, "seed":seed, "profile":profile, "position":position,
                             "delay_s":delay, "monitor_start_s": start})
    return rows


def evaluate(row):
    with tempfile.TemporaryDirectory() as tmp:
        key = ThermalKey(row["seed"], row["profile"])
        bench = Bench(key, Path(tmp), task=key.task, thermal_profile=key.thermal_profile)
        try:
            book = Skillbook(bench, "C", key.task, "event")
            shared = prepare(bench, book, row["position"])
            ready_s = bench.steps / bench.hz
            difference = round(row["monitor_start_s"] * bench.hz) - bench.steps
            if difference < 0:
                raise ValueError("Calibration did not allow time to stage the robot")
            bench.advance(difference)
            geometry = measure(bench)
            prewet = bench.lab.first_wet_s is not None
            # Take the most recently completed shared 4-Hz frame and then each future frame up to 12 s.
            # A fully settled subpage pair is available by the common start.
            current_C = bench.lab.estimate(bench.last_thermal)
            hit = current_C >= THRESHOLD_C
            checks = 1
            if not hit:
                event = book.step({"skill":"sense_heat","at_s":WINDOW_S,"roi_at_least_C":THRESHOLD_C})
                current_C = event["sensors"]["thermal"]["cup_surface_roi_median_C"]
                checks += event["sampling"]["frames_checked"]
                hit = event["sampling"]["reason"] == "roi_threshold"
            sample_s = round(bench.thermal_t, 6)
            command_s = None
            if hit:
                due = bench.steps + round(row["delay_s"]*bench.hz)
                deadline = round(WINDOW_S*bench.hz)
                bench.advance(min(due, deadline)-bench.steps)
                if due <= deadline:
                    command_s = bench.steps / bench.hz
                    dip(book, row["position"])
            outcome = book.step({"skill":"finish"})
            lab = bench.lab
            wet = lab.first_wet_s
            celsius = None if wet is None else float(lab.celsius(wet))
            heated = lab.first_crossing_s is not None
            hot_entry = wet is not None and celsius >= THRESHOLD_C and wet <= WINDOW_S
            success = bool(outcome["success"] and (hot_entry if heated else wet is None))
            pad_load = read_taxels(bench.model, bench.data)[:, :, 2].sum(axis=1)
            return {**row,"post_pick_sha256":shared,"ready_s":ready_s,**geometry,"prewet":prewet,
                    "event":hit,"checks":checks,"event_or_deadline_s":sample_s,"reply_C":current_C,
                    "command_s":command_s,"first_wet_s":wet,"entry_C":celsius,"longest_wet_s":lab.longest_dip_s,
                    "true_crossing_s":lab.first_crossing_s,"pulse_center_s":float(lab.center_s),
                    "pulse_peak_C":float(lab.peak_C),"hot_entry":hot_entry,"cold_entry":wet is not None and celsius < THRESHOLD_C,
                    "end_left_Fz_N":round(float(pad_load[0]),4),"end_right_Fz_N":round(float(pad_load[1]),4),
                    "end_s":round(bench.data.time,6),"legacy_success":outcome["success"],
                    "legacy_reason":outcome["reason"],"success":success}
        finally:
            bench.camera.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--workers",type=int,choices=[1,2],default=2)
    args = p.parse_args()
    args.out.mkdir(exist_ok=True,parents=True)
    if (args.out/"trials.jsonl").exists():
        p.error("Choose a fresh results directory")
    with ProcessPoolExecutor(args.workers) as pool:
        calibration = list(pool.map(development, POSES))
        if any(row["ever_wet_before_command"] for row in calibration):
            raise ValueError("At least one planned staging pose caused premature contact in development")
        # Allow a full 0.25 s camera cycle after the slowest pose finishes. Same for every condition.
        start = (math.ceil(max(row["ready_s"] for row in calibration)*4)+1)/4
        (args.out/"development.json").write_text(json.dumps({"seed": DEV_SEED, "conditions":calibration,
                   "common_start_s":start, "camera_cycle_s":.25, "model_calls":0},indent=2)+"\n")
        plan = assignment(start)
        with (args.out/"assignments.csv").open("w",newline="") as f:
            w=csv.DictWriter(f,fieldnames=plan[0],lineterminator="\n")
            w.writeheader()
            w.writerows(plan)
        with (args.out/"trials.jsonl").open("x") as f:
            for i, row in enumerate(pool.map(evaluate, plan),1):
                f.write(json.dumps(row,allow_nan=False,separators=(",",":"))+"\n")
                f.flush()
                if i % 12 == 0:
                    print(f"{i}/{len(plan)}",flush=True)


if __name__ == "__main__":
    main()
