"""Reproduce the four-second sensor commissioning recording, with no API calls."""
import argparse
import json
from pathlib import Path
import wave

import mujoco as mj
import numpy as np
from PIL import Image, ImageDraw

from can_shell import CanShell
from kinematics import solve_ik, set_jaw_gap, tcp_pose
from sensors import AUDIO_HZ, SUBPAGE_HZ, HERE, CameraRig, ThermalCamera, AudioMic, POINTS_M, read_taxels

DT = .25
DEFAULT_OUTPUT = HERE.parent / "docs" / "media"
THERMAL_SCALE = [18., 38.]
TACTILE_SCALE = [0., 2.]
DEPTH_SCALE = [.195, .7]
THERMAL_RAMP = ["#171937", "#493a87", "#ac4776", "#f48658", "#ffed91"]
DEPTH_RAMP = ["#b7fff0", "#68cbb8", "#328f9e", "#25485f", "#10202c"]
TACTILE_RAMP = ["#313b38", "#247a3b", "#48a20d", "#76b900", "#ceff7c"]


def colorize(values, limits, palette, invalid=(29, 33, 37)):
    rgb = np.array([tuple(bytes.fromhex(s[1:])) for s in palette])
    finite = np.isfinite(values)
    unit = np.clip((np.where(finite, values, limits[0]) - limits[0]) / (limits[1] - limits[0]), 0., 1.)
    positions = np.linspace(0., 1., len(rgb))
    pixels = np.stack([np.interp(unit, positions, rgb[:, j]) for j in range(3)], axis=-1).astype(np.uint8)
    pixels[~finite] = invalid
    return pixels


def tactile_map(reading):
    img = Image.new("RGB", (210, 244), (18, 24, 29))
    draw = ImageDraw.Draw(img)
    colors = colorize(np.maximum(reading[:, 2], 0.), TACTILE_SCALE, TACTILE_RAMP)
    xy = POINTS_M[:, :2] * 1000
    xy = (xy - (xy.min(axis=0) + xy.max(axis=0)) / 2) * (188. / np.ptp(xy, axis=0).max())
    for (x, y), color in zip(xy, colors):
        px, py = 105 + x, 122 - y
        draw.ellipse((px-4, py-4, px+4, py+4), fill=tuple(int(v) for v in color))
    return img


def write_pcm24(path, values):
    integer = np.round(np.clip(values, -1., 1.) * (2**23 - 1)).astype(np.int32)
    packed = np.column_stack([(integer >> shift) & 255 for shift in (0, 8, 16)]).astype(np.uint8)
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 3, AUDIO_HZ, 0, "NONE", "not compressed"))
        wav.writeframes(packed.tobytes())


def smoothstep(t):
    x = np.clip(t, 0., 1.)
    return x*x*(3 - 2*x)


def bench_targets(model, data):
    # New fixture coordinates for commissioning. They are never agent inputs.
    data.qpos[:5] = np.radians([0, -47, 38, 69, -83])
    mj.mj_forward(model, data)
    ready = solve_ik(model, data, [.190, .046, .080], -15.)
    data.qpos[:5] = ready
    down = solve_ik(model, data, [.190, .046, .024], -10.)
    set_jaw_gap(model, data, 72.)
    data.qpos[5:7] = data.ctrl[5:7]
    data.ctrl[:5] = ready
    mj.mj_forward(model, data)
    return ready, down


def drive_fixture(model, data, t, ready, down):
    arm_fraction = smoothstep((t - .25) / .9) - smoothstep((t - 3.65) / .70)
    data.ctrl[:5] = (1. - arm_fraction)*ready + arm_fraction*down
    jaw_fraction = smoothstep((t - 1.35) / .7) - smoothstep((t - 3.0) / .70)
    set_jaw_gap(model, data, 72. - 51.*jaw_fraction)


def phase_at(t):
    if t <= .25: return "ready"
    if t <= 1.35: return "approach"
    if t <= 2.05: return "close"
    if t <= 3.: return "hold"
    if t <= 3.75: return "release"
    return "retract"


def update_clearance(model, data, robot_geoms, rig_geoms, best):
    # Cull by circumscribed bounding spheres before evaluating convex-geom distances.
    offsets = data.geom_xpos[robot_geoms, None, :] - data.geom_xpos[rig_geoms]
    bounds = np.linalg.norm(offsets, axis=2) - model.geom_rbound[robot_geoms, None] - model.geom_rbound[rig_geoms]
    for i, j in zip(*np.where(bounds < best)):
        best = min(best, mj.mj_geomDistance(model, data, robot_geoms[i], rig_geoms[j], best, None))
    return best


def fixture_controller(model, data):
    targets = bench_targets(model, data)
    return lambda t: drive_fixture(model, data, t, *targets)


def run(output, scene, *, controller=fixture_controller, duration=4.5, phase=phase_at, prefix="media", save_images=True, on_thermal=None):
    output.mkdir(parents=True, exist_ok=True)
    media = output / "frames"
    if save_images:
        media.mkdir(exist_ok=True)
    model = mj.MjModel.from_xml_path(str(scene))
    data = mj.MjData(model)
    drive = controller(model, data)
    shell = CanShell(model)
    cameras, thermal, audio = CameraRig(model), ThermalCamera(model), AudioMic(model)
    physics_hz = round(1. / model.opt.timestep)
    n_step = round(duration * physics_hz)
    audio_stream = np.empty(n_step * audio.count, np.float32)
    frames, raw = [], {k: [] for k in ("frame_t_s", "tactile_t_s", "taxels_xyz_N", "arm_rad",
                                        "jaw_slide_m", "rgb_left", "rgb_right", "wrist_rgb", "depth_mm",
                                        "thermal_C", "thermal_subpage_t_s", "ee_m")}
    robot_geoms = [i for i in range(model.ngeom) if int(model.body_rootid[model.geom_bodyid[i]]) == model.body("base").id and model.geom_group[i] in (0, 2, 3)]
    rig_ids = [model.body(n).id for n in ("thermal_stand", "audio_stand")]
    rig_geoms = [i for i in range(model.ngeom) if int(model.body_rootid[model.geom_bodyid[i]]) in rig_ids]
    robot_geoms, rig_geoms = np.array(robot_geoms), np.array(rig_geoms)
    clear_min = .75
    try:
        previous_subpage = 0.
        for step in range(1, n_step + 1):
            t = (step - 1) / physics_hz
            drive(t)
            mj.mj_step(model, data)
            # Update derived kinematics and contact forces to the newly integrated state.
            mj.mj_forward(model, data)
            t = step / physics_hz
            clear_min = update_clearance(model, data, robot_geoms, rig_geoms, clear_min)
            audio_stream[(step-1)*audio.count:step*audio.count] = audio.sample_step(data, shell.update(data))
            if step % (physics_hz // 100) == 0:
                raw["tactile_t_s"].append(t)
                raw["taxels_xyz_N"].append(read_taxels(model, data).astype(np.float32))
            # At 500 Hz, 0.125 s falls between physics ticks. Round each
            # hardware-clock deadline independently and retain its actual timestamp.
            half = int(np.floor(t * SUBPAGE_HZ + .5))
            due = int(np.floor(half * physics_hz / SUBPAGE_HZ + .5))
            if half == 0 or step != due:
                continue
            thermal.capture_subpage(data, (half - 1) % 2, shell.temperature_offsets())
            if half % 2:
                previous_subpage = t
                continue
            if on_thermal is not None:
                on_thermal(model, data, t)
            rgb, depth = cameras.read(data)
            read = raw["taxels_xyz_N"][-1]
            normal = np.maximum(read[..., 2], 0.)
            samples = audio_stream[(step-round(DT*physics_hz))*audio.count:step*audio.count]
            peaks = [float(np.max(np.abs(x))) for x in np.array_split(samples, 32)]
            decibels = 20 * np.log10(max(1e-12, np.sqrt(np.mean(samples**2))))
            frame_id = f"{len(frames):03d}"
            record = {"t": t, "phase": phase(t), "normal_N": normal.sum(axis=1).round(5).tolist(),
                      "taxels_N": normal.round(5).tolist(), "taxels_xyz_N": read.astype(float).round(7).tolist(),
                      "thermal_C": thermal.frame.round(1).tolist(),
                      "audio_dbfs": round(float(decibels), 2), "audio_peaks": np.round(peaks, 6).tolist(),
                      "thermal_range_C": [float(thermal.frame.min()), float(thermal.frame.max())],
                      "ee_m": tcp_pose(data)[0].round(6).tolist(),
                      "depth_valid_pct": round(float(np.isfinite(depth).mean()*100), 2)}
            for key, pixels in rgb.items():
                filename = f"{frame_id}-{key}.jpg"
                if save_images:
                    Image.fromarray(pixels).save(media / filename, quality=88)
                    record[key] = f"{prefix}/frames/{filename}"
                raw[key].append(pixels)
            if save_images:
                images = {"depth": Image.fromarray(colorize(depth, DEPTH_SCALE, DEPTH_RAMP)),
                          "thermal": Image.fromarray(colorize(thermal.frame, THERMAL_SCALE, THERMAL_RAMP)),
                          "tactile_left": tactile_map(read[0]), "tactile_right": tactile_map(read[1])}
                for key, img in images.items():
                    filename = f"{frame_id}-{key}.png"
                    img.save(media / filename)
                    record[key] = f"{prefix}/frames/{filename}"
            frames.append(record)
            raw["frame_t_s"].append(t)
            raw["arm_rad"].append(data.qpos[:5].copy())
            raw["jaw_slide_m"].append(data.qpos[5:7].copy())
            raw["ee_m"].append(tcp_pose(data)[0].copy())
            raw["thermal_subpage_t_s"].append((previous_subpage, t))
            raw["thermal_C"].append(thermal.frame.copy().astype(np.float32))
            raw["depth_mm"].append(np.round(np.nan_to_num(depth)*1000).astype(np.uint16))
    finally:
        cameras.close()
    if not any(min(f["normal_N"]) > .2 for f in frames):
        raise RuntimeError("Commissioning sequence did not produce bilateral pad contact")
    if clear_min <= .005 or np.max(np.abs(audio_stream)) >= .99999:
        raise RuntimeError("Mount clearance or audio headroom check failed")
    np.savez_compressed(output / "bench-raw.npz", **raw, taxel_xyz_mm=POINTS_M*1000)
    write_pcm24(output / "bench.wav", audio_stream)
    bundle = {"dt_s": DT, "duration_s": duration, "audio": f"{prefix}/bench.wav", "raw": f"{prefix}/bench-raw.npz",
              "thermal_Cscale": THERMAL_SCALE, "depth_mscale": DEPTH_SCALE,
              "tactile_Nscale": TACTILE_SCALE, "taxel_xy_mm": (POINTS_M[:, :2]*1000).round(3).tolist(),
              "taxel_xyz_mm": (POINTS_M*1000).tolist(),
              "tactile_hz": 100, "thermal_pair_hz": SUBPAGE_HZ/2, "audio_hz": AUDIO_HZ,
              "thermal_palette": THERMAL_RAMP, "depth_palette": DEPTH_RAMP, "tactile_palette": TACTILE_RAMP,
              "min_diagnostic_mount_clearance_m": round(float(clear_min), 5), "clearance_sample_hz": physics_hz, "mujoco_version": mj.__version__,
              "kind": "simulation commissioning fixture", "frames": frames}
    (output / "trace.json").write_text(json.dumps(bundle, separators=(",", ":"), allow_nan=False) + "\n")
    print(f"{len(frames)} frames, {len(raw['tactile_t_s'])} tactile samples, {len(audio_stream)} PCM samples")
    print(f"Sampled robot-to-stand clearance {clear_min*1000:.1f} mm")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--scene", type=Path, default=HERE / "preview_scene.xml")
    args = parser.parse_args()
    run(args.out, args.scene)
