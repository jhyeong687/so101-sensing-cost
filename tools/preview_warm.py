"""Export side RGB and native-resolution thermal images for matched pilot starts."""
import argparse
import json
from pathlib import Path
import sys

import mujoco as mj
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "environment"))
from bench_capture import THERMAL_RAMP, THERMAL_SCALE, colorize
from pilot import EpisodeKey, SPACING, VISIBILITY, mission, reset
from sensors import CameraRig, SUBPAGE_HZ, ThermalCamera


def export_pair(output, seed, spacing):
    output.mkdir(parents=True, exist_ok=True)
    pair = {"source": "MuJoCo sensor observation", "seed": seed, "spacing": spacing,
            "rgb_size_px": [640, 360], "thermal_size_px": [32, 24], "thermal_scale_C": THERMAL_SCALE,
            "thermal_palette": THERMAL_RAMP, "rgb_cameras": ["rgb_scene_left", "rgb_scene_right"],
            "thermal_camera": "mlx90640", "conditions": {}}
    thermal_frames = []
    for visibility in VISIBILITY:
        key = EpisodeKey(seed, visibility, spacing)
        model, data = reset(key)
        sensors = CameraRig(model)
        thermal = ThermalCamera(model, seed=7149, surface_overrides=mission(key).surface_overrides)
        subpage_times = []
        try:
            step = 0
            for parity in (0, 1):
                deadline = int(np.floor((parity + 1) / (model.opt.timestep * SUBPAGE_HZ) + .5))
                mj.mj_step(model, data, nstep=deadline-step)
                mj.mj_forward(model, data)
                step = deadline
                thermal.capture_subpage(data, parity)
                subpage_times.append(round(data.time, 6))
            images, _ = sensors.read(data)
            condition = {"t_s": round(data.time, 6), "thermal_subpage_t_s": subpage_times,
                         "thermal_range_C": [float(thermal.frame.min()), float(thermal.frame.max())]}
            for side in ("left", "right"):
                filename = f"{visibility}-{side}.jpg"
                Image.fromarray(images[f"rgb_{side}"]).save(output / filename, quality=94)
                condition[f"rgb_{side}"] = filename
            filename = f"{visibility}-thermal.png"
            Image.fromarray(colorize(thermal.frame, THERMAL_SCALE, THERMAL_RAMP)).save(output / filename)
            thermal_frames.append(thermal.frame.copy())
            condition["thermal"] = filename
            pair["conditions"][visibility] = condition
        finally:
            sensors.close()
    if not np.array_equal(*thermal_frames):
        raise RuntimeError("Paired conditions produced different thermal observations")
    pair["thermal_C"] = thermal_frames[0].tolist()
    (output / "pair.json").write_text(json.dumps(pair, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "media" / "warm")
    parser.add_argument("--seed", type=int, default=2026120101)
    parser.add_argument("--spacing", choices=SPACING, default="open")
    args = parser.parse_args()
    export_pair(args.out, args.seed, args.spacing)
