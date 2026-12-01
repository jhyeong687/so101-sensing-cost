"""Audit the simulated CP-M3025 point map and encoding against public/local references.

Run from a prepared checkout with the simulation dependencies. If the exact
manufacturer-provided high-speed-board example is supplied, the check also runs
its original point decoder offline; it never opens a serial port or GUI.
"""
import argparse
import ast
from contextlib import redirect_stdout
import hashlib
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import mujoco as mj
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "environment"))
from bench_capture import bench_targets, smoothstep
from kinematics import set_jaw_gap
from paxini_payload import decode_pad

COORD_SHA = "a0812215aa2a8d260204beeaa5dcd1e18bf39a9817cc18efb04014faef382bcc"
HAND_SHA = "a447f49a6521ca5711d0b3ea4f21bfe446232190f28d107ebca9da4119813cb0"
COORD_URL = ("https://github.com/Jingyi-Z/paxini-sdk/blob/79c82145f88e158dd7706736e8c07f14f11cbd7a/"
             "paxini_sdk/data/pxsr_stdcp03b_points.json")
SIDES = ("left", "right")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def coordinate_check(raw, trace):
    p = ROOT / "environment/pxsr_stdcp03b_points.json"
    assert sha256(p) == COORD_SHA
    reference = json.loads(p.read_text())
    ids = [point["index"] for point in reference["points"]]
    assert ids == list(range(1, 78)) and reference["units"] == "millimeters"
    xyz = np.array([[point[f"{axis}_mm"] for axis in "xyz"] for point in reference["points"]])
    npz_delta = float(np.max(abs(xyz - raw["taxel_xyz_mm"])))
    web_delta = float(np.max(abs(xyz - np.asarray(trace["taxel_xyz_mm"]))))
    assert max(npz_delta, web_delta) < 1e-9
    values = raw["taxels_xyz_N"]
    ts = raw["tactile_t_s"]
    web_force_delta = 0.
    for f in trace["frames"]:
        k = int(np.argmin(abs(ts - f["t"])))
        assert abs(ts[k] - f["t"]) < 1e-8
        web_force_delta = max(web_force_delta, float(np.max(abs(np.asarray(f["taxels_xyz_N"]) - values[k]))))
    assert web_force_delta <= 5.1e-8
    return {"points_per_pad": len(ids), "point_id_range": [ids[0], ids[-1]], "axis_order": ["x", "y", "z"],
            "coordinate_unit": reference["units"], "same_local_order_on": list(SIDES),
            "array_row_zero_vendor_point_id": 1, "last_row_vendor_point_id": 77, "sdk_url": COORD_URL,
            "sdk_json_sha256": COORD_SHA, "xlsx_named_by_sdk": reference["source_xlsx"],
            "xlsx_independently_verified": False, "max_raw_coordinate_error_mm": npz_delta,
            "max_web_coordinate_error_mm": web_delta, "max_web_vector_error_N": web_force_delta,
            "checked_web_vectors": len(trace["frames"])*2*77,
            "geometry_span_mm": np.ptp(xyz, axis=0).round(6).tolist()}


def hand_decoder(path):
    if not path or not path.is_file():
        return None
    if sha256(path) != HAND_SHA:
        raise ValueError("Local manufacturer example differs from the audited version")
    module = ast.parse(path.read_bytes().decode("utf-8-sig"))
    cls = next(n for n in module.body if isinstance(n, ast.ClassDef) and n.name == "HighSpeedCommBoard")
    fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "_parse_single_sensor_force")
    # Evaluate only the original pure per-module parser. No vendor source or UI dependencies shipped.
    namespace = {"List": list, "Dict": dict}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), str(path), "exec"), namespace)
    stub = SimpleNamespace(log=lambda *unused: None, _get_cached_point_count=lambda *unused: 77)
    return lambda payload: namespace[fn.name](stub, payload, "fixture")


def quantization_check(values, ts, decoder):
    lo = np.array([-128, -128, 0]); hi = np.array([127, 127, 255])
    counts = np.rint(values * 10)
    quantized = np.clip(counts, lo, hi)
    payloads = np.bitwise_and(quantized.astype(np.int16), 255).astype(np.uint8)
    decoded = np.empty_like(values)
    ref_errors = 0
    with open(os.devnull, "w") as quiet, redirect_stdout(quiet):
        for t in range(len(values)):
            for side in range(2):
                packet = payloads[t, side].tobytes()
                decoded[t, side] = decode_pad(packet)
                if decoder:
                    original = decoder(packet)
                    ref_errors += sum(r["index"] != i or
                                      not np.array_equal(r["scaled"], decoded[t, side, i])
                                      for i, r in enumerate(original))
                    assert len(original) == 77
        if decoder:
            edges = np.tile([128, 127, 255, 127, 128, 0], 39).astype(np.uint8)[:231].tobytes()
            assert np.array_equal([r["scaled"] for r in decoder(edges)], decode_pad(edges))
    assert ref_errors == 0 and np.array_equal(quantized / 10, decoded)
    err = decoded - values
    over_range = (values < lo / 10) | (values > hi / 10)
    peak_idx = np.unravel_index(np.argmax(values[..., 2]), values[..., 2].shape)
    t, side, point = map(int, peak_idx)
    axis = (0, 1, 2)
    return {"scope": "simulated continuous N through synthetic 231-byte distributed-force payloads; not hardware accuracy",
            "sim_samples": len(values), "pad_payloads": len(values)*2, "vectors": int(values[..., 0].size),
            "axis_components": int(values.size), "quantum_N": .1, "full_scale_min_N": (lo/10).tolist(),
            "full_scale_max_N": (hi/10).tolist(), "overflow_before_rounding_xyz": over_range.sum(axis=axis).tolist(),
            "clipped_after_rounding_xyz": np.sum(counts != quantized, axis=axis).tolist(),
            "max_abs_error_N_xyz": abs(err).max(axis=axis).round(8).tolist(),
            "rms_error_N_xyz": np.sqrt((err**2).mean(axis=axis)).round(8).tolist(),
            "nonzero_input_components_xyz": (values != 0).sum(axis=axis).tolist(),
            "nonzero_rounded_to_zero_xyz": ((values != 0) & (decoded == 0)).sum(axis=axis).tolist(),
            "max_normal_example": {"t_s": float(ts[t]), "side": SIDES[side], "vendor_point_id": point+1,
                                   "xyz_N": values[t, side, point].round(7).tolist(),
                                   "encoded_hex": payloads[t, side, point].tobytes().hex(" "),
                                   "decoded_xyz_N": decoded[t, side, point].tolist()},
            "vendor_example": {"method": "HighSpeedCommBoard._parse_single_sensor_force",
                               "tested": bool(decoder), "source_sha256": HAND_SHA if decoder else None,
                               "compared_vectors": int(values[..., 0].size) if decoder else 0,
                               "different_vectors": int(ref_errors) if decoder else None,
                               "extra_boundary_vectors": 77 if decoder else 0}}


def world_force_check(raw):
    """Independently rotate the solver result and the stored pad sums into world."""
    model = mj.MjModel.from_xml_path(str(ROOT / "environment/preview_scene.xml"))
    data = mj.MjData(model)
    ready, down = bench_targets(model, data)
    sites = [model.site(s + "_sensor_frame").id for s in SIDES]
    skin_to_pad = {model.geom(s + "_skin").id: i for i, s in enumerate(SIDES)}
    tactile = raw["taxels_xyz_N"].astype(float)
    sample_times = raw["tactile_t_s"]
    due = np.rint(sample_times / model.opt.timestep).astype(int)
    assert np.all(np.diff(due) > 0)
    err = np.zeros(2); normal_dot_err = 0.; active = np.zeros(2, dtype=int)
    frame_dot_err = 0.; sample = 0; example = None
    for step in range(1, due[-1] + 1):
        t = (step-1)*model.opt.timestep
        arm = smoothstep((t-.25)/.9) - smoothstep((t-3.65)/.70)
        data.ctrl[:5] = (1.-arm)*ready + arm*down
        gap = smoothstep((t-1.35)/.7) - smoothstep((t-3.0)/.70)
        set_jaw_gap(model, data, 72.-51.*gap)
        mj.mj_step(model, data)
        if step != due[sample]:
            continue
        mj.mj_forward(model, data)
        world = np.zeros((2, 3))
        wrench = np.zeros(6)
        for k, c in enumerate(data.contact):
            if c.geom1 not in skin_to_pad and c.geom2 not in skin_to_pad:
                continue
            mj.mj_contactForce(model, data, k, wrench)
            f_on_geom2 = c.frame.reshape(3, 3).T @ wrench[:3]
            for g, f in ((c.geom1, -f_on_geom2), (c.geom2, f_on_geom2)):
                if g in skin_to_pad:
                    world[skin_to_pad[g]] += f
        rot = data.site_xmat[sites].reshape(2, 3, 3)
        # Each pad reports an inward, positive compression relative to its local +Z surface normal.
        sums = tactile[sample].sum(axis=1)
        reconstructed = np.einsum("sij,sj->si", rot, sums * [1., 1., -1.])
        err = np.maximum(err, np.linalg.norm(world - reconstructed, axis=1))
        active += np.linalg.norm(world, axis=1) > 1e-6
        normal_dot_err = max(normal_dot_err, abs(float(rot[0,:,2] @ rot[1,:,2]) + 1.))
        frame_dot_err = max(frame_dot_err, float(np.max(abs(rot[0].T @ rot[1] - np.diag([-1.,1.,-1.])))))
        if abs(sample_times[sample]-2.) < 1e-8:
            example = {"t_s": 2., "local_sum_N": sums.round(6).tolist(),
                       "solver_force_world_N": world.round(6).tolist(),
                       "world_direction_of_positive_compression": (-rot[:, :, 2]).round(6).tolist()}
        sample += 1
    assert sample == len(tactile) and min(active) > 0
    assert max(err) < 1e-5 and max(frame_dot_err, normal_dot_err) < 1e-8, (err, frame_dot_err)
    return {"solver_samples_each_pad": sample, "samples_with_nonzero_contact": active.tolist(),
            "max_world_resultant_error_N_left_right": err.tolist(),
            "right_axes_in_left_frame": [[-1,0,0],[0,1,0],[0,0,-1]],
            "max_opposed_normal_dot_error": normal_dot_err,
            "mapping": "world force on pad = pad_rotation @ [Fx,Fy,-Fz]; reported Fz > 0 in compression",
            "representative_simulation_sample": example}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--vendor-example", type=Path, default=ROOT / "local/vendor-reference/Hand_UI.py")
    ap.add_argument("--out", type=Path, default=ROOT / "docs/media/paxini-alignment.json")
    args = ap.parse_args()
    npz = ROOT / "docs/media/bench-raw.npz"
    with np.load(npz) as raw:
        trace = json.loads((ROOT / "docs/media/trace.json").read_text())
        values = raw["taxels_xyz_N"].astype(float); times = raw["tactile_t_s"]
        report = {"source": "independent offline check of commissioning fixture only",
                  "coords": coordinate_check(raw, trace),
                  "encoding": quantization_check(values, times, hand_decoder(args.vendor_example)),
                  "force_frames": world_force_check(raw),
                  "clocks": {"simulation_timebase": "MuJoCo seconds", "tactile_sample_Hz": 100,
                             "sim_step_Hz": 500, "web_snapshot_Hz": 4, "hardware_clock_verified": False,
                             "pxsr_clock_aligned_to_sim": False},
                  "physical_validation": {"serial_measurement": False, "pxsr_screen_pixel_comparison": False,
                      "vendor_workbook_read_directly": False, "per_device_left_right_binding": False,
                      "zero_gain_shear_and_drift_loads": False},
                  "diagnostic_npz_sha256": sha256(npz)}
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False)+"\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
