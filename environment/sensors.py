"""Sensor models for the SO-ARM101 bench. Outputs contain observations only.

Distances in metres, forces in newtons, thermal output in apparent degrees C.
The radiometric and audio response are provisional until physical calibration.
"""
import json
from pathlib import Path

import mujoco as mj
import numpy as np

HERE = Path(__file__).resolve().parent
CALIBRATION = json.loads((HERE / "calibration.json").read_text())
POINT_DATA = json.loads((HERE / "pxsr_stdcp03b_points.json").read_text())["points"]
POINTS_M = np.array([[p[f"{k}_mm"] for k in "xyz"] for p in POINT_DATA]) / 1000
AUDIO_HZ = 48_000
SUBPAGE_HZ = 8
THERMAL_FOV_DEG = (55, 35)
THERMAL_HALF_FOV_TAN = np.tan(np.radians(THERMAL_FOV_DEG) / 2)


def visual_options():
    options = mj.MjvOption()
    options.geomgroup[3:] = 0
    options.sitegroup[:] = 0
    return options


def read_taxels(model, data):
    """All skin contacts contribute, including contacts with another part or the table."""
    result = np.zeros((2, len(POINTS_M), 3))
    pads = {int(model.geom(side + "_skin").id): (i, data.site(side + "_sensor_frame"))
            for i, side in enumerate(("left", "right"))}
    wrench = np.zeros(6)
    for k, contact in enumerate(data.contact):
        for geom_id, sign in ((contact.geom1, -1.), (contact.geom2, 1.)):
            if geom_id not in pads:
                continue
            slot, frame = pads[geom_id]
            axes = frame.xmat.reshape(3, 3)
            local_position = axes.T @ (contact.pos - frame.xpos)
            mj.mj_contactForce(model, data, k, wrench)
            local_force = sign * (axes.T @ contact.frame.reshape(3, 3).T @ wrench[:3])
            local_force[2] *= -1.  # positive output Z denotes compression
            r2 = ((POINTS_M[:, :2] - local_position[:2]) ** 2).sum(axis=1)
            nearest = np.argpartition(r2, 2)[:3]
            weight = 1. / (r2[nearest] + .00065**2)
            result[slot, nearest] += (weight / sum(weight))[:, None] * local_force
    return result


class CameraRig:
    def __init__(self, model):
        self.rgb = mj.Renderer(model, height=360, width=640)
        self.depth = mj.Renderer(model, height=480, width=848)
        self.depth.enable_depth_rendering()
        self.options = visual_options()

    def read(self, data):
        images = {}
        for name, camera in (("rgb_left", "rgb_scene_left"), ("rgb_right", "rgb_scene_right"),
                             ("wrist_rgb", "wrist_rgb")):
            self.rgb.update_scene(data, camera=camera, scene_option=self.options)
            images[name] = self.rgb.render().copy()
        self.depth.update_scene(data, camera="wrist_depth", scene_option=self.options)
        z = self.depth.render()
        valid = (z >= CALIBRATION["depth_min_m"]) & (z <= CALIBRATION["depth_max_m"])
        return images, np.where(valid, z, np.nan)

    def close(self):
        self.rgb.close()
        self.depth.close()


class ThermalCamera:
    """MLX90640 narrow-angle response surrogate with interleaved subpages.

    Four by four first-surface rays per pixel are averaged in radiance space.
    The fixed emissivities, temperatures, offset and noise model are bench
    hypotheses, independent of object markings. They are not MLX accuracy claims.
    """
    def __init__(self, model, seed=402, surface_overrides=None):
        self.model = model
        self.rng = np.random.default_rng(seed)
        self.frame = np.full((24, 32), np.nan)
        self.tracked_surface_id = None
        self.surface_visibility = np.zeros_like(self.frame)
        self.checker = np.indices(self.frame.shape).sum(axis=0) % 2
        self.fixed_offset = self.rng.normal(0., .12, self.frame.shape)
        self.camera = model.camera("mlx90640").id
        self.subsample = 4
        h, w = 24 * self.subsample, 32 * self.subsample
        y, x = np.indices((h, w))
        tan_x, tan_y = THERMAL_HALF_FOV_TAN
        dirs = np.stack([(2 * (x + .5) / w - 1) * tan_x,
                         (1 - 2 * (y + .5) / h) * tan_y,
                         -np.ones_like(x)], axis=2)
        self.rays = dirs.reshape(-1, 3)
        self.rays /= np.linalg.norm(self.rays, axis=1, keepdims=True)
        self.ids = np.empty(len(self.rays), np.int32)
        self.dist = np.empty(len(self.rays))
        self.mask = np.array([1, 1, 1, 0, 0, 0], dtype=np.uint8)
        ambient_C = 22.
        self.room = (ambient_C + 273.15) ** 4
        self.radiance = np.empty(model.ngeom)
        self.surface_K = np.empty(model.ngeom)
        self.emissivity = np.empty(model.ngeom)
        cans = mj.mj_name2id(model, mj.mjtObj.mjOBJ_GEOM, "panel_1_00") >= 0
        for geom_id in range(model.ngeom):
            geom = model.geom(geom_id)
            body = model.body(int(model.body_rootid[geom.bodyid[0]])).name
            # Both primary canisters receive the same temperature by default.
            # Signed overrides allow randomly assigned, independent thermal conditions.
            if geom.name.endswith("servo") or geom.name == "servo":
                temp, emissivity = 30., .85
            elif body.startswith("canister"):
                temp, emissivity = (surface_overrides or {}).get(body, (31.5, .94))
                if geom.name.startswith("bare_metal") or (cans and geom.name.startswith(("lid_", "pull_tab_"))):
                    emissivity = .25  # nominal uncoated aluminium rim in a diffuse ambient room
            else:
                temp, emissivity = ambient_C, .92
            self.surface_K[geom_id] = temp + 273.15
            self.emissivity[geom_id] = emissivity
            self.radiance[geom_id] = emissivity * (temp + 273.15) ** 4 + (1 - emissivity) * self.room

    def capture_subpage(self, data, parity, surface_delta_K=None):
        basis = data.cam_xmat[self.camera].reshape(3, 3)
        directions = np.ascontiguousarray(self.rays @ basis.T).ravel()
        mj.mj_multiRay(self.model, data, data.cam_xpos[self.camera], directions, self.mask,
                       True, -1, self.ids, self.dist, None, len(self.ids), 3.)
        radiance_table = self.radiance
        if surface_delta_K:
            radiance_table = self.radiance.copy()
            for geom_id, rise in surface_delta_K.items():
                kelvin = self.surface_K[geom_id]
                radiance_table[geom_id] += self.emissivity[geom_id] * ((kelvin + rise)**4 - kelvin**4)
        radiance = np.where(self.ids < 0, self.room, radiance_table[self.ids])
        s = self.subsample
        mixed = radiance.reshape(24, s, 32, s).mean(axis=(1, 3)) ** .25 - 273.15
        self.ideal_apparent_C = mixed  # auditor only, prior to simulated pixel offset, noise and quantization
        apparent = mixed + self.fixed_offset + self.rng.normal(0., .24, self.frame.shape)
        selected = self.checker == parity
        if self.tracked_surface_id is not None:
            hits = self.ids.reshape(24,s,32,s) == self.tracked_surface_id
            visibility = hits.mean(axis=(1,3))
            self.surface_visibility[selected] = visibility[selected]
        self.frame[selected] = np.round(apparent[selected], 1)


class AudioMic:
    """Uncalibrated dry, mono, synthetic microphone driven by solver contacts/motion.

    This proxy uses a global damped impact mode and speed-dependent servo hum.
    It does not model air propagation delay, content sound, room paths or UMIK
    gain/frequency response. Relative level drops with source-capsule distance.
    """
    def __init__(self, model, seed=489):
        self.model = model
        self.rng = np.random.default_rng(seed)
        self.phase = 0.
        self.impact_env = 0.
        self.shell_env = 0.
        self.shell_age_s = 0.
        self.prev_forces = {}
        self.count = int(round(model.opt.timestep * AUDIO_HZ))
        if abs(self.count - model.opt.timestep * AUDIO_HZ) > 1e-6:
            raise ValueError("Audio block requires an integer number of samples per physics step")
        self.u = np.arange(self.count) / AUDIO_HZ
        self.decay = np.exp(-self.u / .012)
        self.offset = 0

    def sample_step(self, data, shell_events=()):
        mic = data.site("mic_capsule").xpos
        current = {}
        locations = {}
        wrench = np.zeros(6)
        for k, c in enumerate(data.contact):
            pair = tuple(sorted((int(c.geom1), int(c.geom2))))
            mj.mj_contactForce(self.model, data, k, wrench)
            current[pair] = current.get(pair, 0.) + max(0., wrench[0])
            locations[pair] = c.pos
        for pair, force in current.items():
            rise = max(0., force - self.prev_forces.get(pair, 0.))
            path = max(np.linalg.norm(locations[pair] - mic), .08)
            self.impact_env += min(rise, 15.) * .009 * .34 / path
        self.prev_forces = current
        arm_speed = float(np.linalg.norm(data.qvel[:5]))
        jaw_speed = float(np.linalg.norm(data.qvel[5:7]))
        motor_distance = max(np.linalg.norm(data.body("gripper").xpos - mic), .08)
        drive = min(.8, arm_speed + 15 * jaw_speed)
        hz = 235 + 130 * drive
        phase = self.phase + 2 * np.pi * hz * self.u
        hum = (.0005 + .018 * drive) * (.34 / motor_distance) * (np.sin(phase) + .32 * np.sin(phase * 2))
        self.phase = (self.phase + 2 * np.pi * hz * self.count / AUDIO_HZ) % (2 * np.pi)
        time = self.u + self.offset / AUDIO_HZ
        ring = .67 * np.sin(2 * np.pi * 862 * time) + .33 * np.sin(2 * np.pi * 1680 * time)
        output = hum + min(self.impact_env, .7) * self.decay * ring + self.rng.normal(0., .0008, self.count)
        if len(shell_events):
            self.shell_env = min(.55, self.shell_env + sum(.13*.34/max(.08, np.linalg.norm(p-mic)) for p in shell_events))
            self.shell_age_s = 0.
        if self.shell_env > 1e-8:
            age = self.shell_age_s + self.u
            click = .65*np.sin(2*np.pi*1410*age) + .35*np.sin(2*np.pi*2670*age)
            output += self.shell_env*np.exp(-self.u/.018)*click
            self.shell_age_s += self.count / AUDIO_HZ
            self.shell_env *= np.exp(-self.count/AUDIO_HZ/.018)
        self.impact_env *= np.exp(-self.count / AUDIO_HZ / .012)
        self.offset += self.count
        return np.clip(output, -1., 1.).astype(np.float32)
