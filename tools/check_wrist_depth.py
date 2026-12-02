"""Check native wrist depth against independent rays through the same pixel centers."""
import argparse
import json
from pathlib import Path
import tempfile

import mujoco as mj
import numpy as np

from run_astra_study import Bench, DropperKey, EpisodeKey, ThermalKey
from sensors import CALIBRATION, visual_options

ROOT = Path(__file__).resolve().parents[1]


def compare(bench):
    model, data = bench.model, bench.data
    cam = model.camera("wrist_depth").id
    opt = visual_options()
    renderer = bench.camera.depth
    renderer.update_scene(data, camera="wrist_depth", scene_option=opt)
    field = renderer.render()
    height, width = field.shape
    fx, fy = model.cam_intrinsic[cam, :2] * model.cam_resolution[cam] / model.cam_sensorsize[cam]
    assert np.all(model.cam_intrinsic[cam, 2:] == 0) and [width, height] == list(model.cam_resolution[cam])
    orientation = data.cam_xmat[cam].reshape(3, 3)
    near, far = CALIBRATION["depth_min_m"], CALIBRATION["depth_max_m"]
    valid = (field >= near) & (field <= far)
    errors = []
    mask_mismatches = 0
    rays = 0
    geom_id = np.empty(1, np.int32)
    for y in range(11, height-7, 18):
        for x in range(13, width-7, 20):
            axis_ray = np.array([(x + .5 - width/2)/fx, (height/2 - y - .5)/fy, -1.])
            norm = np.linalg.norm(axis_ray)
            ray_length = mj.mj_ray(model, data, data.cam_xpos[cam], orientation @ (axis_ray/norm),
                                   opt.geomgroup, True, -1, geom_id)
            depth = ray_length / norm
            within_range = near <= depth <= far
            mask_mismatches += int(valid[y, x] != within_range)
            rays += 1
            if within_range and valid[y, x]:
                errors.append(1000 * abs(float(field[y, x]) - depth))
    return dict(rays=rays, valid_ray_pairs=len(errors), mask_mismatches=mask_mismatches,
                native_valid_pixel_fraction=float(valid.mean()), fx_px=float(fx), fy_px=float(fy),
                abs_error_mm=dict(zip(("median", "p95", "p99", "max"), np.quantile(errors,[.5,.95,.99,1.]).tolist())))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--runs", type=Path, default=ROOT/"runs/wait-study")
    p.add_argument("--out", type=Path, required=True)
    args=p.parse_args()
    data={}
    for task in ("warm_transfer", "can_transfer", "thermal_window", "dropper"):
        case=json.loads((args.runs/task/"manifest.json").read_text())["plan"][0].copy()
        case.pop("condition")
        kind={"thermal_window": ThermalKey, "dropper": DropperKey}.get(task,EpisodeKey)
        key=kind(**case)
        profile=getattr(key,"fixture_profile",getattr(key,"thermal_profile",None))
        with tempfile.TemporaryDirectory() as tmp:
            bench=Bench(key,Path(tmp),task=getattr(key,"task",None),thermal_profile=profile)
            try:
                data[task]=dict(seed=key.seed, sim_s=bench.data.time, **compare(bench))
            finally:
                bench.camera.close()
    report=dict(scope="simulated native wrist depth at the first assigned reset in each task",
                distance="camera-axis meters; axial range mask; no physical sensor accuracy estimate",
                mujoco=mj.__version__, tasks=data)
    args.out.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(sum(row["rays"] for row in data.values()),"rays;",sum(row["mask_mismatches"] for row in data.values()),"mask disagreements")


if __name__=="__main__":
    main()
