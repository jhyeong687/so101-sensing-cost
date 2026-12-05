"""Run three ordinary sensing branches, immediate bundling, and a clock-matched local hold."""
import hashlib
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "tools"))
from check_post_action_sensing import Bench, EpisodeKey, Skillbook, OBSERVATIONS, canonical_sample

# Each C branch issues exactly one ordinary sensing skill per endpoint. The
# additional touch samples cover approach and release. Branches cover the same
# physical scene, so duplicate requests at release are replication, not new cases.
SKILLS = [
    ("look_left", "measure_depth", "feel_contact"),
    ("look_right", "look_wrist", "feel_contact"),
    ("feel_contact", "sense_heat", "listen"),
    ("feel_contact", "feel_contact", "feel_contact"),
]


def snapshot(bench):
    return {"step": bench.steps, "sim_s": round(bench.data.time, 6),
            "qpos": bench.data.qpos.tolist(), "qvel": bench.data.qvel.tolist(),
            "ctrl": bench.data.ctrl.tolist()}


def samples(packet):
    return {c: canonical_sample(v) for c, v in packet.items()}


def replay(key, branch, folder):
    folder.mkdir()
    bench = Bench(key, folder)
    try:
        ordinary = branch.startswith("C")
        book = Skillbook(bench, "C" if ordinary else "E")
        book.greeting()
        x, y = bench.data.body(bench.mission.warm_body).xpos[:2].tolist()
        motions = [{"skill": "move", "xyz_m": [x, y, .076], "tilt_deg": -16},
                   {"skill": "move", "xyz_m": [x, y, .024], "tilt_deg": -6},
                   {"skill": "set_grip", "gap_mm": 26}, {"skill": "set_grip", "gap_mm": 64}]
        endpoints = []
        for i, (cmd, menu) in enumerate(zip(motions, SKILLS)):
            chosen = list(dict.fromkeys(menu))
            req = dict(cmd)
            if branch == "E":
                req["observe_after"] = chosen
            packet = book.step(req)["sensors"]
            immediate = snapshot(bench)
            immediate_samples = samples(packet)
            assert bool(packet) == (branch == "E")
            if ordinary:
                skill = menu[int(branch[1:])]
                result = book.step({"skill": skill})["sensors"]
                assert set(result) == set(OBSERVATIONS[skill])
            else:
                # Hold previous control until exactly the ordinary acquisition instant.
                # This local wait is applied to E as well so the NEXT action starts
                # at the same time. The matched branch returns its own packet here.
                bench.advance(len(bench.ring))
                channels = [c for skill in chosen for c in OBSERVATIONS[skill]]
                result = bench.packet(channels) if branch == "matched" else {}
            late = snapshot(bench)
            assert late["step"] - immediate["step"] == len(bench.ring)
            assert np.isclose(late["sim_s"] - immediate["sim_s"], .25)
            assert late["ctrl"] == immediate["ctrl"]
            endpoints.append({"motion": i + 1, "command": cmd, "immediate": immediate,
                              "immediate_samples": immediate_samples,
                              "late": late, "late_samples": samples(result)})
        return endpoints
    finally:
        bench.camera.close()


def fz(sample):
    return round(sum(point[2] for point in sample["xyz_N"]), 6)


def payload_hash(packet):
    nonclock = {k: v for k, v in packet.items() if k != "t_s"}
    return hashlib.sha256(json.dumps(nonclock, sort_keys=True).encode()).hexdigest()


def main():
    branches = ["C0", "C1", "C2", "E", "matched"]
    comparisons = []
    evidence = []
    for i in range(4):
        key = EpisodeKey(2026155000 + i, ("labelled", "thermal_only")[i % 2],
                         ("open", "close")[i // 2], "can")
        with tempfile.TemporaryDirectory() as temp:
            runs = {branch: replay(key, branch, Path(temp) / branch) for branch in branches}
        for branch, endpoints in runs.items():
            for end in endpoints:
                evidence.append({"seed": key.seed, "visibility": key.visibility, "spacing": key.spacing,
                                 "branch": branch, **end})
        for j in range(4):
            e, m = runs["E"][j], runs["matched"][j]
            united = {}
            for branch in branches:
                t = runs[branch][j]
                assert t["command"] == e["command"] and t["immediate"] == e["immediate"]
                assert t["late"] == e["late"], (key.seed, j, branch)
                if branch.startswith("C"):
                    for c, sample in t["late_samples"].items():
                        if c in united:
                            assert united[c] == sample
                        united[c] = sample
            assert united == m["late_samples"]
            assert set(united) == set(e["immediate_samples"])
            comparisons.append({
                "seed": key.seed, "motion": j + 1, "e_start_s": e["immediate"]["sim_s"],
                "c_start_s": m["late"]["sim_s"],
                "max_abs_qpos_change": float(np.abs(np.subtract(e["immediate"]["qpos"], m["late"]["qpos"])).max()),
                "max_abs_qvel_change": float(np.abs(np.subtract(e["immediate"]["qvel"], m["late"]["qvel"])).max()),
                "same_instant_state_equal_all_five": True,
                "channels": {c: {"e_sample_s": old["t_s"], "c_sample_s": united[c]["t_s"],
                                 "same_instant_sample_equal": True,
                                 "payload_changed_excluding_timestamp": payload_hash(old) != payload_hash(united[c]),
                                 **({"immediate_Fz_N": fz(old), "late_Fz_N": fz(united[c])}
                                    if c.startswith("touch_") else {})}
                             for c, old in e["immediate_samples"].items()}})
        print("completed seed", key.seed, flush=True)
    bilateral = [row["channels"] for row in comparisons if row["motion"] == 3]
    assert any(min(pad[k] for channel, pad in row.items() if channel.startswith("touch_")) > 0
               for row in bilateral for k in ["immediate_Fz_N", "late_Fz_N"])
    for name, rows in [("trials.jsonl", evidence), ("comparisons.jsonl", comparisons)]:
        (HERE / name).write_text("".join(json.dumps(r, allow_nan=False) + "\n" for r in rows))
    print(len(evidence), "endpoint records,", sum(len(r["channels"]) for r in comparisons), "matched channel samples")


if __name__ == "__main__":
    main()
