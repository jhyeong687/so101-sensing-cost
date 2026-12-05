"""Regrade the two test-strip studies from held-out raw signals and physical outcomes."""
import csv
import json
from collections import Counter
from pathlib import Path

import numpy as np

HERE=Path(__file__).resolve().parent


def read(study):
    return [json.loads(line) for line in (HERE/study/"evaluation/trials.jsonl").read_text().splitlines()]


def write(study, rows):
    with (HERE/study/"counts.csv").open("w") as f:
        table=csv.DictWriter(f, fieldnames=list(rows[0]),lineterminator="\n")
        table.writeheader()
        table.writerows(rows)


def summarize_heat():
    rows=read("thermal")
    assert len(rows)==72
    assert len({(r["seed"],r["pattern"],r["policy"]) for r in rows})==72
    results=[]
    for policy in ["consecutive","latest_only","first_frame"]:
        totals=Counter()
        for r in (r for r in rows if r["policy"]==policy):
            with np.load(HERE/"thermal/evaluation"/r["frames"]) as raw:
                assert np.allclose(raw["timestamps_s"],r["acquired_s"])
                assert raw["apparent_C"].shape==(len(r["read_C"]),24,32)
                # Fixed central 4x4 field in the original cup scene.
                estimates=[round(float(np.median(im[10:14,14:18])),2) for im in raw["apparent_C"]]
                assert estimates==r["read_C"]
            hot=[c>=34 for c in r["true_gate_C"]]
            valid=[t for t,h1,h2 in zip((7.25,9.5),hot,hot[1:]) if h1 and h2]
            required=bool(valid)
            assert (valid[0] if valid else None)==r["expected_pair_s"]
            if r["first_wet_s"] is None:
                code="missed_dip" if required else "correct_dry"
            elif not valid or r["command_s"]<valid[0] or r["first_wet_C"]<34:
                code="incorrect_dip"
            else:
                physical=(r["first_wet_s"]<=12 and r["longest_dip_s"]>=.5-1e-6 and
                          min(r["final_load_N"])>=.1 and r["clearance_mm"]>=10)
                code="correct_dip" if physical else "incomplete_dip"
            assert r["outcome"]==code
            totals[code]+=1
        results.append(dict(policy=policy,scenes=sum(totals.values()),passed=totals["correct_dip"]+totals["correct_dry"],
                            **{s:totals[s] for s in ("correct_dip","correct_dry","missed_dip","incorrect_dip","incomplete_dip")}))
    write("thermal",results)
    return results


def summarize_compound():
    rows=read("thermal-touch")
    assert len(rows)==64 and len({(r["seed"],r["tab"],r["history"],r["policy"]) for r in rows})==64
    results=[]
    for policy in ("both","no_touch","no_history","fixed_tight"):
        selected=[r for r in rows if r["policy"]==policy]
        for r in selected:
            bits = [c>=34 for c in r["gate_truth_C"]]
            eligible = [t for t,a,b in zip((7.25,9.5),bits,bits[1:]) if a and b]
            if eligible:
                correct=(r["command_s"] is not None and r["command_s"]>=eligible[0] and r["wet_s"] is not None
                         and r["wet_s"]<=12 and r["entry_C"]>=34 and r["longest_dip_s"]>=.5-1e-6)
            else:
                correct=r["wet_s"] is None and r["command_s"] is None and r["finish_s"]>=12-1e-6
            assert r["passed"]==(correct and r["final_bilateral_tab_contact"] and r["clearance_mm"]>=10)
        regular=[max(r["postgrasp_N"]) for r in selected if r["tab"]=="regular"]
        results.append(dict(policy=policy, scenes=len(selected),passed=sum(r["passed"] for r in selected),
                            regular_pass=sum(r["passed"] for r in selected if r["tab"]=="regular"),
                            narrow_pass=sum(r["passed"] for r in selected if r["tab"]=="narrow"),
                            regrasp=sum(r["regrasp"] for r in selected),regular_median_peak_of_two_pads_N=round(float(np.median(regular)),3)))
    write("thermal-touch",results)
    return results


if __name__=="__main__":
    print(summarize_heat())
    print(summarize_compound())
