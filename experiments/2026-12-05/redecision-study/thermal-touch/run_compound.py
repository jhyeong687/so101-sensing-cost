"""Physically regrasp a strip if needed, then act on the evolving thermal history."""
import argparse
import csv
import itertools
import json
import random
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "thermal"))
from run import GATES, Bench, ProgrammedCup, Skillbook, ThermalKey, decide, dip, move, read_taxels


def occupied(bench):
    pairs = {frozenset((c.geom1, c.geom2)) for c in bench.data.contact if c.dist <= 0}
    target = bench.model.geom("strip_tab").id
    return all(frozenset((bench.model.geom(side+"_skin").id, target)) in pairs for side in ("left", "right"))


def loads(bench):
    return read_taxels(bench.model, bench.data)[:, :, 2].sum(axis=1)


def run_trial(args, recorder=None):
    seed, pattern, tab, policy = args
    with tempfile.TemporaryDirectory() as tmp:
        key = ThermalKey(seed, "late_near")
        bench = Bench(key, Path(tmp), task=key.task, thermal_profile=key.thermal_profile)
        try:
            if tab == "narrow":
                bench.model.geom("strip_tab").size[:2] = [.010, .007]
            cup = ProgrammedCup(bench.model, seed, pattern)
            bench.lab = cup
            cup.configure_thermal(bench.heat)
            if recorder is not None:
                recorder.attach(bench)
            book = Skillbook(bench, "C", key.task, "event")
            book.greeting()
            move(book, .190, .046, .025, -4)
            initial_gap = 12 if policy == "fixed_tight" else 15
            book.step({"skill":"set_grip","gap_mm":initial_gap})
            bench.advance(bench.hz//4)
            initial_loads = loads(bench)
            use_touch = policy in {"both", "no_history"}
            retry = use_touch and min(initial_loads) < .1
            if retry:
                book.step({"skill":"set_grip","gap_mm":12})
            grip_loads = loads(bench)
            move(book,.190,.046,.062,-11)
            move(book,.174,-.057,.063,-13)
            ready = bench.data.time
            observed=[]
            action_time=None
            for t in GATES:
                steps = round(t*bench.hz) - bench.steps
                if steps < 0:
                    raise ValueError("Robot missed registered read time")
                bench.advance(steps)
                assert abs(bench.thermal_t - t)<1e-6
                observed.append(cup.estimate(bench.last_thermal))
                if decide("latest_only" if policy=="no_history" else "consecutive", observed):
                    action_time=t
                    dip(book)
                    break
            if action_time is None:
                bench.advance(12*bench.hz - bench.steps)
            wet = cup.first_wet_s
            true_gates = [cup.celsius(t) for t in GATES]
            pair = next((GATES[i] for i in (1,2) if min(true_gates[i-1:i+1])>=34),None)
            entry_C = None if wet is None else cup.celsius(wet)
            held = occupied(bench)
            clearance = float(bench.data.site("paper_tip").xpos[2] - cup.water)
            if pair is None:
                correct = action_time is None and wet is None and bench.data.time >= 12 - 1e-6
            else:
                correct = (action_time is not None and action_time >= pair and wet is not None and wet<=12 and
                           entry_C >= 34 and cup.longest_dip_s >= .5 - 1e-6)
            return dict(seed=seed,history=pattern,tab=tab,policy=policy,initial_gap_mm=initial_gap,
                        initial_load_N=initial_loads.tolist(),used_touch=use_touch,regrasp=bool(retry),
                        postgrasp_N=grip_loads.tolist(),ready_s=ready,fresh_roi_C=observed,
                        gate_truth_C=true_gates,earliest_qualified_s=pair,command_s=action_time,
                        wet_s=wet,entry_C=entry_C,longest_dip_s=cup.longest_dip_s,final_bilateral_tab_contact=held,
                        clearance_mm=clearance*1000,finish_s=bench.data.time,
                        passed=bool(correct and held and clearance>=.010))
        finally:
            bench.camera.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",required=True,type=Path)
    parser.add_argument("--development",action="store_true")
    args=parser.parse_args()
    rng=random.Random(2026193100)
    plan=[]
    seeds=[2026193020] if args.development else [2026193100,2026193101]
    patterns=["011"] if args.development else ["011","101","110","010"]
    for seed,pattern,tab in itertools.product(seeds,patterns,["regular","narrow"]):
        policies=["both","no_touch","no_history","fixed_tight"]
        rng.shuffle(policies)
        plan.extend((seed,pattern,tab,p) for p in policies)
    args.output.mkdir(parents=True,exist_ok=True)
    with (args.output/"assignments.csv").open("x") as f:
        writer=csv.writer(f,lineterminator="\n")
        writer.writerow(("seed","history","tab","policy"))
        writer.writerows(plan)
    with (args.output/"trials.jsonl").open("x") as f, ProcessPoolExecutor(2) as pool:
        for row in pool.map(run_trial,plan):
            f.write(json.dumps(row,allow_nan=False)+"\n")
            f.flush()
    print("Finished",len(plan),"compound episodes",flush=True)


if __name__ == "__main__":
    main()
