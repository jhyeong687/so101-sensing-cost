"""Audit the actuator path on independent calibration scenes with a privileged target pose."""
import argparse
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "environment"))
from pilot import EpisodeKey, SPACING, VISIBILITY
from pilot_console import Bench


def run(key, directory):
    bench = Bench(key, directory)
    try:
        obs = bench.mission
        target = bench.data.body(obs.warm_body)
        distractor = bench.data.body(f"canister_{3-obs.warm_index}")
        xy = target.xpos[:2].copy().tolist()
        home_z = float(target.xpos[2])
        distractor_start = distractor.xpos[:2].copy()

        def move(point, tilt):
            result = bench.execute({"op": "act", "xyz_m": point, "tilt_deg": tilt})
            return float(result["tcp_error_m"])

        errors = [
            move([*xy, .075], -16),
            move([*xy, .008], -4),
        ]
        bench.execute({"op": "act", "gap_mm": 21})
        errors.append(move([*xy, .051], -9))
        lift_mm = float((target.xpos[2]-home_z)*1000)
        errors.extend((move([.200, -.071, .051], -9), move([.200, -.071, .012], -4)))
        bench.execute({"op": "act", "gap_mm": 55})
        errors.append(move([.200, -.071, .064], -13))
        result = bench.execute({"op": "finish"})
        return {"seed": key.seed, "visibility": key.visibility, "spacing": key.spacing,
                "success": result["success"], "reason": result["reason"], "lift_mm": lift_mm,
                "max_tcp_error_mm": max(errors)*1000,
                "distractor_net_displacement_mm": float(np.linalg.norm(distractor.xpos[:2]-distractor_start)*1000)}
    finally:
        bench.camera.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--seed-start", type=int, default=2026120250)
    args = parser.parse_args()
    summary = []
    with tempfile.TemporaryDirectory(prefix="transport-envelope-") as tmp:
        keys = [EpisodeKey(args.seed_start+3*i+j, v, s)
                for i, (v,s) in enumerate((v,s) for v in VISIBILITY for s in SPACING) for j in range(3)]
        for key in keys:
            try:
                row = run(key, Path(tmp))
            except ValueError as error:
                row = {"seed": key.seed, "visibility": key.visibility, "spacing": key.spacing,
                       "success": False, "reason": str(error)}
            summary.append(row)
            print(row, flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({
        "scope": "privileged actuator sanity check; independent calibration scenes",
        "completed": len(summary), "success": sum(r["success"] for r in summary),
        "episodes": summary,
    }, indent=2, allow_nan=False)+"\n")


if __name__ == "__main__":
    main()
