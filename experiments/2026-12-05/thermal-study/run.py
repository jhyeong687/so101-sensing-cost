"""Paired fixed-controller counterfactuals on independently reset MuJoCo test-strip scenes."""
import argparse
import csv
import hashlib
import json
import random
import platform
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from check_hot_immersion import Bench, Skillbook, ThermalKey, move, pick
from lab_tasks import PULSE_PROFILES, THRESHOLD_C, WINDOW_S
import mujoco
import numpy as np


def delay_source():
    table = ROOT / "experiments/2026-12-02/data/agents/thermal_window/transport-calls.csv"
    with table.open() as f:
        row = min(csv.DictReader(f), key=lambda r: float(r["response_wall_s"]))
    return {"path": str(table.relative_to(ROOT)), "case": row["case"], "call": int(row["call"]),
            "skill": row["action"], "wall_s": float(row["response_wall_s"])}


def assignment():
    rows = []
    fastest = delay_source()["wall_s"]
    rng = random.Random(2026161000)
    for i, profile in enumerate(PULSE_PROFILES):
        for j in range(3):
            seed = 2026161000 + 100 * i + j
            variants = [("local_trigger", 0.0)]
            variants += [(policy, delay) for delay in (0., .5, 2., fastest)
                         for policy in ("remote_latched", "remote_recheck")]
            rng.shuffle(variants)
            for policy, delay in variants:
                rows.append({"id": len(rows) + 1, "seed": seed, "profile": profile, "policy": policy,
                             "injected_delay_s": delay})
    return rows


def evaluate(row, recorder=None):
    profile, policy = row["profile"], row["policy"]
    with tempfile.TemporaryDirectory() as tmp:
        bench = Bench(ThermalKey(row["seed"], profile), Path(tmp), task="thermal_window", thermal_profile=profile)
        try:
            if recorder is not None:
                recorder.attach(bench)
            book = Skillbook(bench, "C", "thermal_window", "event")
            book.greeting()
            pick(book)
            move(book, .174, -.057, .063, -13)
            ready = bench.steps / bench.hz
            initial = hashlib.sha256(bench.data.qpos.tobytes() + bench.data.qvel.tobytes()).hexdigest()
            event = book.step({"skill": "sense_heat", "at_s": WINDOW_S, "roi_at_least_C": THRESHOLD_C})
            sample = event["sensors"]["thermal"]
            hit = event["sampling"]["reason"] == "roi_threshold"
            action = "no_trigger"
            recheck_s = recheck_C = command_s = response_due_s = None
            if hit:
                wait_steps = round(row["injected_delay_s"] * bench.hz)
                due = bench.steps + wait_steps
                deadline = round(WINDOW_S * bench.hz)
                response_due_s = due / bench.hz
                bench.advance(min(due, deadline) - bench.steps)
                if due > deadline:
                    action = "deadline_before_command"
                else:
                    allow = True
                    if policy == "remote_recheck":
                        recheck_s = round(bench.thermal_t, 6)
                        recheck_C = bench.lab.estimate(bench.last_thermal)
                        allow = recheck_C >= THRESHOLD_C
                    if allow:
                        action = "dip"
                        command_s = bench.steps / bench.hz
                        move(book, .204, -.029, .063, -13)
                        move(book, .204, -.029, .021, -4)
                        for _ in range(3):
                            book.step({"skill": "feel_contact"})
                        move(book, .204, -.029, .063, -13)
                    else:
                        action = "fresh_guard_veto"
                        bench.advance(deadline - bench.steps)
            original = book.step({"skill": "finish"})
            lab = bench.lab
            wet = lab.first_wet_s
            true_C = float(lab.celsius(wet)) if wet is not None else None
            crossed = lab.first_crossing_s is not None
            hot_entry = wet is not None and wet <= WINDOW_S and true_C >= THRESHOLD_C
            success = bool(original["success"] and (hot_entry if crossed else wet is None))
            return {**row, "ready_s": ready, "staged_state_sha256": initial,
                    "thermal_frames_checked": event["sampling"]["frames_checked"], "event_found": hit,
                    "event_or_deadline_sample_s": sample["t_s"], "apparent_C": sample["cup_surface_roi_median_C"],
                    "response_due_s": response_due_s, "recheck_sample_s": recheck_s, "recheck_C": recheck_C,
                    "controller_action": action, "dip_command_s": command_s,
                    "pulse_center_s": float(lab.center_s), "pulse_peak_C": float(lab.peak_C),
                    "true_crossing_s": lab.first_crossing_s, "first_wet_s": wet, "entry_C": true_C,
                    "longest_consecutive_dip_s": lab.longest_dip_s,
                    "end_s": round(bench.data.time, 6), "hot_entry": hot_entry,
                    "cold_entry": wet is not None and true_C < THRESHOLD_C,
                    "legacy_event_success": original["success"], "legacy_reason": original["reason"],
                    "success": success}
        finally:
            bench.camera.close()


def write_table(path, rows):
    with path.open("w", newline="") as out:
        w = csv.DictWriter(out, fieldnames=rows[0], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def provenance():
    inputs = [HERE / "run.py", ROOT / "tools/check_hot_immersion.py", ROOT / "tools/run_astra_study.py",
              ROOT / delay_source()["path"]]
    for path in (ROOT / "environment").rglob("*"):
        if path.suffix.lower() in (".py", ".xml", ".json", ".stl", ".obj", ".png"):
            inputs.append(path)
    return {"experiment": "thermal_study_fixed_controller", "model_calls": 0, "api_usd": 0,
            "physics_hz": 500, "thermal_hz": 4, "temperature_C": THRESHOLD_C, "window_s": WINDOW_S,
            "delay_source": delay_source(), "python": platform.python_version(),
            "mujoco": mujoco.__version__, "numpy": np.__version__,
            "file_sha256": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                            for p in sorted(inputs)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, choices=[1, 2], default=2)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    if (args.out / "trials.jsonl").exists():
        parser.error("This destination already contains a trial ledger; choose a fresh output directory")
    plan = assignment()
    write_table(args.out / "assignments.csv", plan)
    (args.out / "provenance.json").write_text(json.dumps(provenance(), indent=2) + "\n")
    with (args.out / "trials.jsonl").open("x") as out, ProcessPoolExecutor(args.workers) as pool:
        for i, r in enumerate(pool.map(evaluate, plan), 1):
            out.write(json.dumps(r, allow_nan=False, separators=(",", ":")) + "\n")
            out.flush()
            if i % 9 == 0:
                print(f"{i}/{len(plan)}", flush=True)


if __name__ == "__main__":
    main()
