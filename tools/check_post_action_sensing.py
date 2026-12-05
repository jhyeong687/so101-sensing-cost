"""Replay identical motions in three interfaces and compare physical state and delivered sensor packets."""
import argparse
import hashlib
import json
import tempfile
from pathlib import Path

import numpy as np

from run_astra_study import Bench, EpisodeKey, Skillbook
from skillbook import OBSERVATIONS


def canonical_sample(sample):
    result = dict(sample)
    if "image" in result:
        result["image"] = hashlib.sha256(Path(result["image"]).read_bytes()).hexdigest()
    return result


def replay(key, arm, path):
    path.mkdir()
    bench = Bench(key, path)
    try:
        book = Skillbook(bench, arm)
        greeting = book.greeting()
        # These known coordinates are only for testing the sensor interface.
        x, y = bench.data.body(bench.mission.warm_body).xpos[:2].tolist()
        records = []
        motions = [
            ({"skill": "move", "xyz_m": [x, y, .076], "tilt_deg": -16}, ["look_left", "measure_depth"]),
            ({"skill": "move", "xyz_m": [x, y, .024], "tilt_deg": -6}, ["look_right", "look_wrist"]),
            ({"skill": "set_grip", "gap_mm": 26}, ["feel_contact", "sense_heat", "listen"]),
            ({"skill": "set_grip", "gap_mm": 64}, []),
        ]
        for action, selected in motions:
            request = dict(action)
            if arm == "E":
                request["observe_after"] = selected
            result = book.step(request)
            sensors = result["sensors"]
            if arm == "C":
                assert not sensors
            if arm == "E":
                assert set(sensors) == {c for s in selected for c in OBSERVATIONS[s]}
            state = hashlib.sha256(bench.data.qpos.tobytes() + bench.data.qvel.tobytes()).hexdigest()
            records.append((bench.steps, state, {c: canonical_sample(v) for c, v in sensors.items()}))
        assert ("initial" in greeting) == (arm == "A")
        steps = bench.steps
        for bad in ({"skill": "finish", "observe_after": ["listen"]},
                    {"skill": "set_grip", "gap_mm": 26, "observe_after": ["invalid"]}):
            try:
                book.step(bad)
            except ValueError:
                assert bench.steps == steps
            else:
                raise AssertionError("Invalid request was accepted")
        return records
    finally:
        bench.camera.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    checks = []
    for index in range(4):
        key = EpisodeKey(2026155000 + index, ("labelled", "thermal_only")[index % 2],
                         ("open", "close")[index // 2], "can")
        with tempfile.TemporaryDirectory() as folder:
            records = {arm: replay(key, arm, Path(folder) / arm) for arm in "ACE"}
        for step, (full, separate, bundled) in enumerate(zip(*(records[k] for k in "ACE")), 1):
            assert full[:2] == separate[:2] == bundled[:2]
            for channel, sample in bundled[2].items():
                assert sample == full[2][channel], (key, channel, step)
            loads = [sum(f[2] for f in bundled[2][side]["xyz_N"]) for side in ("touch_left", "touch_right")
                     if side in bundled[2]]
            checks.append({"seed": key.seed, "motion": step, "physics_steps": full[0], "state_sha256": full[1],
                           "matching_channels": list(bundled[2]), "bilateral_load_N": loads})
    assert any(row["bilateral_load_N"] and min(row["bilateral_load_N"]) > 0 for row in checks)
    args.out.write_text(json.dumps({"model_calls": 0, "scene_resets": 12, "matched_endpoints": checks}, indent=2) + "\n")
    print(len(checks), "matched endpoints;", sum(len(r["matching_channels"]) for r in checks), "matched samples")


if __name__ == "__main__":
    main()
