"""Check, reconsider and physically dip a held test strip in MuJoCo."""
import argparse
import csv
import hashlib
import itertools
import json
import random
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from check_hot_immersion import Bench, Skillbook, ThermalKey, move, pick
from lab_tasks import ThermalWindow
from sensors import read_taxels

GATES = (5.0, 7.25, 9.5)
MODES = ("consecutive", "first_frame", "latest_only")
SEEDS = range(2026192100, 2026192103)


class ProgrammedCup(ThermalWindow):
    def __init__(self, model, seed, pattern):
        super().__init__(model, "late_near", seed)
        rng = np.random.default_rng([seed, 641])
        self.levels = [float((38 if c == "1" else 29) + rng.uniform(-.45, .45)) for c in pattern]
        self.times = [0.25, 3.75]
        self.values = [26., 26.]
        for gate, temperature in zip(GATES, self.levels):
            self.times.extend([gate - .45, gate + 1.15])
            self.values.extend([temperature, temperature])

    def celsius(self, t):
        return float(np.interp(t, self.times, self.values))


def dip(book):
    move(book, .204, -.029, .063, -13)
    move(book, .204, -.029, .021, -4)
    for _ in range(3):
        book.step({"skill": "feel_contact"})
    move(book, .204, -.029, .063, -13)


def decide(mode, readings):
    if len(readings) == 1:
        return False
    if mode == "first_frame":
        return readings[0] >= 34
    if mode == "latest_only":
        return readings[-1] >= 34
    return min(readings[-2:]) >= 34


def evaluate(job):
    seed, pattern, mode, output = job
    with tempfile.TemporaryDirectory() as scratch:
        key = ThermalKey(seed, "late_near")
        bench = Bench(key, Path(scratch), task=key.task, thermal_profile=key.thermal_profile)
        try:
            cup = ProgrammedCup(bench.model, seed, pattern)
            bench.lab = cup
            cup.configure_thermal(bench.heat)
            book = Skillbook(bench, "C", key.task, "event")
            book.greeting()
            pick(book)
            move(book, .174, -.057, .063, -13)
            staged = hashlib.sha256(bench.data.qpos.tobytes() + bench.data.qvel.tobytes()).hexdigest()
            frames, readings, sensor_times = [], [], []
            command = None
            for gate in GATES:
                steps = round(gate * bench.hz) - bench.steps
                assert steps >= 0
                bench.advance(steps)
                assert abs(bench.thermal_t - gate) < 1e-6
                frames.append(bench.last_thermal.copy())
                sensor_times.append(gate)
                readings.append(cup.estimate(frames[-1]))
                if decide(mode, readings):
                    command = gate
                    dip(book)
                    break
            if command is None:
                bench.advance(12 * bench.hz - bench.steps)
            truth = [cup.celsius(t) for t in GATES]
            first_pair = next((GATES[i] for i in (1, 2) if min(truth[i-1:i+1]) >= 34), None)
            wetted = cup.first_wet_s
            wet_c = cup.celsius(wetted) if wetted is not None else None
            clearance = float(bench.data.site("paper_tip").xpos[2] - cup.water)
            force = read_taxels(bench.model, bench.data)[:, :, 2].sum(axis=1)
            contact_grade = cup.grade(bench.data)[0] if wetted is not None else False
            if wetted is None:
                outcome = "correct_dry" if first_pair is None and bench.data.time >= 12-1e-6 else "missed_dip"
            elif first_pair is None or command is None or command < first_pair or wet_c < 34:
                outcome = "incorrect_dip"
            else:
                physically_complete = wetted <= 12 and cup.longest_dip_s >= .5-1e-6 and clearance >= .010 and min(force) >= .1 and contact_grade
                outcome = "correct_dip" if physically_complete else "incomplete_dip"
            capture = f"{seed}-{pattern}-{mode}.npz"
            np.savez_compressed(output / "ir" / capture, timestamps_s=sensor_times, apparent_C=np.stack(frames))
            considered = []
            for i in range(1, len(sensor_times)):
                used = ([sensor_times[0]] if mode == "first_frame" else
                        [sensor_times[i]] if mode == "latest_only" else sensor_times[i-1:i+1])
                considered.append(dict(decision_s=sensor_times[i], input_s=used,
                                       action="dip" if command == sensor_times[i] else "wait"))
            return dict(seed=seed, pattern=pattern, policy=mode, shared_initial_state=staged,
                        true_gate_C=truth, acquired_s=sensor_times, read_C=readings, decisions=considered,
                        expected_pair_s=first_pair, command_s=command, first_wet_s=wetted, first_wet_C=wet_c,
                        longest_dip_s=cup.longest_dip_s, clearance_mm=clearance*1000, final_load_N=force.tolist(),
                        finish_s=bench.data.time, outcome=outcome, frames="ir/"+capture)
        finally:
            bench.camera.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--development", action="store_true")
    parser.add_argument("--workers", type=int, default=2)
    args=parser.parse_args()
    root=args.output
    root.mkdir(exist_ok=True,parents=True)
    (root/"ir").mkdir(exist_ok=True)
    rng=random.Random(2026192100)
    plan=[]
    for seed in ([2026192099] if args.development else SEEDS):
        for pattern in (["011"] if args.development else map("".join,itertools.product("01",repeat=3))):
            order=list(MODES)
            rng.shuffle(order)
            plan.extend((seed,pattern,mode,root) for mode in order)
    with (root/"assignments.csv").open("x") as f:
        writer=csv.writer(f,lineterminator="\n")
        writer.writerow(("seed","thermal_history","policy"))
        writer.writerows(job[:3] for job in plan)
    with (root/"trials.jsonl").open("x") as f, ProcessPoolExecutor(args.workers) as pool:
        for row in pool.map(evaluate,plan):
            f.write(json.dumps(row,allow_nan=False)+"\n")
            f.flush()
    print("Finished",len(plan),"physical episodes",flush=True)


if __name__ == "__main__":
    main()
