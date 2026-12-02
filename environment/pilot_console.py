"""A local JSON-lines interface to the pilot. A caller chooses each action and sensor."""
import argparse
import json
import sys
import tempfile
from pathlib import Path

import mujoco as mj
import numpy as np
from PIL import Image

from bench_capture import colorize, DEPTH_RAMP, THERMAL_RAMP
from can_shell import CanShell
from lab_tasks import ThermalStrip, WINDOW_S, lab_scene
from kinematics import solve_ik, set_jaw_gap, tcp_pose
from pilot import EpisodeKey, GOAL, HANDLING_RULE, SAMPLES, SPACING, VISIBILITY, mission, reset, terminal_grade
from sensors import AUDIO_HZ, CALIBRATION, POINTS_M, SUBPAGE_HZ, AudioMic, CameraRig, ThermalCamera, read_taxels

CHANNELS = ("rgb_left", "rgb_right", "wrist_rgb", "depth", "touch_left", "touch_right", "thermal", "audio")
CAMERAS = {"rgb_left": "rgb_scene_left", "rgb_right": "rgb_scene_right", "wrist_rgb": "wrist_rgb",
           "depth": "wrist_depth", "thermal": "mlx90640"}


class Bench:
    def __init__(self, key, folder, record_tactile=False, task=None, thermal_profile=None):
        self.lab = None
        if task is None:
            self.model, self.data = reset(key)
            self.mission = mission(key)
            surface_overrides = self.mission.surface_overrides
        else:
            profile = thermal_profile or ("early_hot" if task == "thermal_window" else "warming")
            self.model, self.data, self.lab = lab_scene(task, profile, key.seed)
            surface_overrides = None
        self.shell = CanShell(self.model)
        self.folder = folder
        self.camera = CameraRig(self.model)
        seeds = np.random.SeedSequence(key.seed).generate_state(2)
        self.heat = ThermalCamera(self.model, seed=int(seeds[0]), surface_overrides=surface_overrides)
        if isinstance(self.lab, ThermalStrip):
            self.lab.configure_thermal(self.heat)
        self.mic = AudioMic(self.model, seed=int(seeds[1]))
        self.hz = round(1 / self.model.opt.timestep)
        self.ring = np.zeros((round(.25 * self.hz), self.mic.count), dtype=np.float32)
        self.operator_samples = [] if record_tactile else None
        self.steps = self.seq = 0
        self.last_thermal = None
        self.thermal_t = None
        self.advance(len(self.ring))

    def equipment(self):
        cameras = {}
        for channel, name in CAMERAS.items():
            cam = self.model.camera(name).id
            resolution = self.model.cam_resolution[cam]
            focal = self.model.cam_intrinsic[cam, :2] * resolution / self.model.cam_sensorsize[cam]
            cameras[channel] = {"width_height_px": resolution.tolist(),
                                "nominal_focal_xy_px": focal.round(3).tolist(),
                                "principal_point": "image centre"}
        return {"base_axes": "+X forward, +Y left, +Z up", "table_z_m": CALIBRATION["floor_m"],
                "cameras": cameras, "camera_basis": "columns are image right, up, backward in base frame",
                "taxel_xyz_mm_in_force_array_order": (POINTS_M * 1000).round(3).tolist(),
                "taxel_force_axes": "pad-local X/Y shear, positive Z compression, newtons",
                "depth_scale_m": [CALIBRATION["depth_min_m"], CALIBRATION["depth_max_m"]],
                "depth_low_to_high_rgb": DEPTH_RAMP, "thermal_scale_C": [18, 38],
                "thermal_low_to_high_rgb": THERMAL_RAMP}

    def robot_state(self):
        mid, tilt = tcp_pose(self.data)
        return {"sim_t_s": round(self.data.time, 5), "ee_m": mid.round(5).tolist(),
                "tilt_deg": round(float(np.degrees(tilt)), 2),
                "roll_deg": round(float(np.degrees(self.data.joint("wrist_roll").qpos[0])), 2),
                "gripper_gap_mm": round(float(82.414 - 1000 * self.data.qpos[5:7].sum()), 2)}

    def advance(self, steps):
        for _ in range(steps):
            mj.mj_step(self.model, self.data)
            mj.mj_forward(self.model, self.data)
            if self.lab is not None:
                self.lab.update(self.data)
            self.ring[self.steps % len(self.ring)] = self.mic.sample_step(self.data, self.shell.update(self.data))
            self.steps += 1
            if self.operator_samples is not None and self.steps % (self.hz // 100) == 0:
                forces = read_taxels(self.model, self.data)
                self.operator_samples.append((self.steps/self.hz, forces))
            page = int(np.floor(self.steps * SUBPAGE_HZ / self.hz + .5))
            deadline = int(np.floor(page * self.hz / SUBPAGE_HZ + .5))
            if page and self.steps == deadline:
                offsets = (self.lab.thermal_offsets(self.data.time) if isinstance(self.lab,ThermalStrip)
                           else self.shell.temperature_offsets())
                self.heat.capture_subpage(self.data, (page - 1) % 2, offsets)
                if page % 2 == 0:
                    self.last_thermal = self.heat.frame.copy()
                    self.thermal_t = self.data.time

    def scheduled_heat(self, channels, deadline, threshold=None):
        """Observe one future frame on the fixed 4 Hz clock, then return control."""
        if "thermal" not in channels or not isinstance(self.lab, ThermalStrip):
            raise ValueError("Timed heat requires a calibrated cup observation")
        if type(deadline) not in (float, int) or not np.isfinite(deadline) or not (
            self.steps / self.hz < deadline <= WINDOW_S and float(deadline * 4).is_integer()
        ):
            raise ValueError("Choose a future at_s on the 0.25 s grid, up to 12 s")
        if threshold is not None and (type(threshold) not in (float, int) or not 18 <= threshold <= 38):
            raise ValueError("roi_at_least_C must be within the 18–38 °C sensor scale")
        checked = 0
        reason = "scheduled_time" if threshold is None else "deadline"
        target_step = round(deadline * self.hz)
        period = self.hz // 4
        while self.steps < target_step:
            next_step = target_step if threshold is None else (self.steps // period + 1) * period
            self.advance(next_step - self.steps)
            checked += 1
            if threshold is not None and self.lab.estimate(self.last_thermal) >= threshold:
                reason = "roi_threshold"
                break
        self.seq += 1
        return {**self.robot_state(), "sensors": self.packet(channels),
                "sampling": {"reason": reason, "frames_checked": checked}}

    def execute(self, request):
        if not set(request).issubset({"op", "sensors", "xyz_m", "tilt_deg", "roll_deg", "gap_mm"}):
            raise ValueError("Unknown command field")
        sensors = request.get("sensors", [])
        if not isinstance(sensors, list) or any(s not in CHANNELS for s in sensors):
            raise ValueError("Unknown sensor")
        op = request["op"]
        pose_keys = {"xyz_m", "tilt_deg", "roll_deg", "gap_mm"}
        if op in ("finish", "give_up"):
            if sensors or pose_keys.intersection(request):
                raise ValueError("Terminal request takes no observations or motion")
            if op == "give_up":
                return {"terminal": True, "success": False, "reason": "gave_up"}
            ok, reason = (self.lab.grade(self.data) if self.lab is not None
                          else terminal_grade(self.model, self.data, self.mission))
            return {"terminal": True, "success": ok, "reason": reason}
        if op not in ("observe", "act"):
            raise ValueError("Expected observe, act, finish, or give_up")
        feedback = {}
        if op == "observe":
            if pose_keys.intersection(request):
                raise ValueError("Use act to move")
            if not sensors:
                raise ValueError("Choose at least one sensor")
            # The ring already contains the first acquisition. A new look waits for
            # one more common acquisition interval, including two thermal subpages.
            if self.seq:
                self.advance(len(self.ring))
        else:
            xyz = request.get("xyz_m")
            gap = request.get("gap_mm")
            if xyz is None and (gap is None or "tilt_deg" in request or "roll_deg" in request):
                raise ValueError("Specify a Cartesian target or gap_mm")
            q = self.data.ctrl[:5].copy()
            if xyz is not None:
                tilt = request.get("tilt_deg", 0.)
                roll = request.get("roll_deg", -87.2)
                try:
                    q = solve_ik(self.model, self.data, xyz, tilt, roll)
                except ValueError as error:
                    if not str(error).startswith("IK target outside tolerance:"):
                        raise
                    # A pose feasibility query uses only arm kinematics, never object poses.
                    for angle in sorted(range(-65, 46, 5), key=lambda d: abs(d - tilt)):
                        if angle == tilt:
                            continue
                        try:
                            solve_ik(self.model, self.data, xyz, angle, roll)
                        except ValueError:
                            continue
                        raise ValueError(f"{error}. Same XYZ/roll is reachable at tilt_deg={angle}. Arm stationary.") from error
                    raise
            start = self.data.ctrl.copy()
            goal = start.copy()
            goal[:5] = q
            if gap is not None:
                set_jaw_gap(self.model, self.data, gap)
                goal[5:7] = self.data.ctrl[5:7]
                self.data.ctrl[:] = start
            # Quasi-static motion with a common joint-space speed cap, then settle.
            secs = max(.1, 1.5 * np.max(abs(goal[:5] - start[:5])) / .8,
                       1.5 * np.max(abs(goal[5:7] - start[5:7])) / .025)
            steps = max(1, round(secs * self.hz))
            for k in range(1, steps + 1):
                f = k / steps
                self.data.ctrl[:] = start + (goal - start) * f*f*(3 - 2*f)
                self.advance(1)
            self.advance(round(.18 * self.hz))
            if xyz is not None:
                feedback["tcp_error_m"] = round(float(np.linalg.norm(tcp_pose(self.data)[0] - xyz)), 5)
        self.seq += 1
        feedback.update(self.robot_state())
        feedback["sensors"] = self.packet(sensors)
        return feedback

    def packet(self, channels):
        observations = {}
        if any(s in channels for s in ("rgb_left", "rgb_right", "wrist_rgb", "depth")):
            rgb, depth = self.camera.read(self.data)
        for s in dict.fromkeys(channels):
            sample = {"t_s": round(self.data.time, 5)}
            if s in CAMERAS:
                cam = self.data.camera(CAMERAS[s])
                sample.update(origin_base_m=cam.xpos.round(6).tolist(),
                              axes_in_base=cam.xmat.reshape(3, 3).round(6).tolist())
            if s.startswith("touch_"):
                slot = int(s == "touch_right")
                sample["xyz_N"] = read_taxels(self.model, self.data)[slot].round(4).tolist()
            else:
                if s == "depth":
                    pixels = colorize(depth, [.195, 2.], DEPTH_RAMP, invalid=(0, 0, 0))
                    sample.update(scale_m=[.195, 2.], invalid_rgb=[0, 0, 0])
                elif s == "thermal":
                    pixels = colorize(self.last_thermal, [18, 38], THERMAL_RAMP)
                    sample.update(t_s=round(self.thermal_t, 5), scale_C=[18, 38])
                    if isinstance(self.lab,ThermalStrip):
                        sample["cup_surface_roi_median_C"] = self.lab.estimate(self.last_thermal)
                elif s == "audio":
                    at = self.steps % len(self.ring)
                    wav = np.concatenate((self.ring[at:], self.ring[:at])).ravel()
                    chunks = np.lib.stride_tricks.sliding_window_view(wav, 512)[::128]
                    spec = np.abs(np.fft.rfft(chunks * np.hanning(512), axis=-1)).T / 128
                    db = 20 * np.log10(np.maximum(spec, 1e-8))
                    pixels = np.uint8(np.clip((db[::-1] + 100.) / 100., 0., 1.) * 255)
                    sample.update(span_s=.25, scale_dBFS=[-100, 0], bandwidth_Hz=[0, AUDIO_HZ // 2])
                else:
                    pixels = rgb[s]
                path = self.folder / f"{self.seq:05d}-{s}.png"
                Image.fromarray(pixels).save(path)
                sample["image"] = str(path)
            observations[s] = sample
        return observations


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=20261201)
    parser.add_argument("--visibility", choices=VISIBILITY, default=VISIBILITY[0])
    parser.add_argument("--spacing", choices=SPACING, default="open")
    parser.add_argument("--sample", choices=SAMPLES, default="fixture")
    parser.add_argument("--output-root", type=Path, default=Path("runs"))
    args = parser.parse_args()
    args.output_root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="episode-", dir=args.output_root)).resolve()
    bench = Bench(EpisodeKey(args.seed, args.visibility, args.spacing, args.sample), folder)
    try:
        print(json.dumps({"goal": GOAL, "handling_rule": HANDLING_RULE, "channels": CHANNELS}, ensure_ascii=False), flush=True)
        with (folder / "actions.jsonl").open("x") as log:
            for line in sys.stdin:
                request = None
                try:
                    request = json.loads(line)
                    if not isinstance(request, dict):
                        raise ValueError("Expected an object")
                    result = bench.execute(request)
                except (KeyError, ValueError, TypeError) as e:
                    result = {"error": str(e)}
                log.write(json.dumps({"request": request, "result": result}, ensure_ascii=False) + "\n")
                log.flush()
                print(json.dumps(result, ensure_ascii=False, allow_nan=False), flush=True)
                if result.get("terminal"):
                    break
    finally:
        bench.camera.close()


if __name__ == "__main__":
    main()
