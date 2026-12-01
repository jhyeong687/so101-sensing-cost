"""MuJoCo fixture mechanics, sample heating and independent task graders."""
from pathlib import Path

import mujoco as mj
import numpy as np

from kinematics import set_jaw_gap, solve_ik
from sensors import read_taxels

THRESHOLD_C = 34.
WINDOW_S = 12.
THERMAL_ROI = (slice(10, 14), slice(14, 18))

TASKS = {
    "dropper": ("스포이드의 양쪽 버튼을 눌러 종이 원 안에 물 한 방울을 떨어뜨려 줘. 자국을 확인하고 버튼을 놓은 뒤 완료해 줘.",
                "스포이드는 거치대에 고정되어 있고 종이에 판독 원이 있다."),
    "thermal_strip": ("용액이 34 °C에 도달하면 시험지 끝을 반 초 이상 담갔다가 꺼내 색을 확인해 줘. 12초까지 도달하지 않으면 담그지 말고 완료해 줘.",
                      "고정 열화상에서 컵 중심 판독 영역은 행 10–13, 열 14–17이다. 행과 열은 0부터 센다."),
}


class Dropper:
    def __init__(self, model):
        self.model = model
        self.buttons = np.array([model.joint(name).qposadr[0] for name in ("squeeze_n", "squeeze_s")])
        self.ball = model.body("droplet").id
        self.drop = model.geom("water_drop")
        self.paper = model.geom("witness_paper").id
        self.mark = model.geom("drop_mark")
        self.released = None
        self.landed = None
        self.travel_mm = 0.

    def update(self, data):
        travel_m = np.maximum(data.qpos[self.buttons], 0.)
        self.travel_mm = 1000 * travel_m.sum()
        if self.released is None and self.travel_mm >= 6 and np.all(travel_m >= .002):
            self.released = data.time
            self.model.body_gravcomp[self.ball] = 0
            self.drop.rgba[3] = 1
        if self.released is not None and self.landed is None:
            target = {self.drop.id, self.paper}
            paper_xy = data.geom(self.paper).xpos[:2]
            if any({c.geom1,c.geom2} == target and np.linalg.norm(c.pos[:2]-paper_xy) <= .0055
                   for c in data.contact):
                self.landed = data.time
                self.drop.rgba[3] = 0
                self.mark.rgba[3] = 1

    def grade(self, data):
        if self.landed is None:
            return False, "paper_not_touched_by_drop"
        if self.travel_mm > .1 or np.any(read_taxels(self.model, data)):
            return False, "dropper_still_pressed"
        return True, "single_drop_delivered_and_buttons_released"


class ThermalStrip:
    def __init__(self, model, profile):
        self.model = model
        self.profile = profile
        self.pool = model.geom("sample_pool")
        self.patch = model.geom("test_patch")
        self.dry = self.patch.rgba.copy()
        self.wet = np.array([.18, .46, .72, 1.])
        self.exposure_s = 0.
        self.first_wet_s = None
        self.early_dip = False
        self.immersed = False
        self.depth_mm = 0.
        self.water = model.site("water_surface").pos[2].item()

    def configure_thermal(self, camera):
        camera.tracked_surface_id = self.pool.id
        camera.emissivity[self.pool.id] = .96
        camera.radiance[self.pool.id] = .96 * camera.surface_K[self.pool.id] ** 4 + .04 * camera.room

    def celsius(self, t):
        asymptote = 39. if self.profile == "warming" else 31.
        return asymptote + (25. - asymptote)*np.exp(-t/3.)

    def thermal_offsets(self, t):
        return {self.pool.id: self.celsius(t)-22.}

    @staticmethod
    def estimate(thermal_frame):
        return round(float(np.median(thermal_frame[THERMAL_ROI])), 2)

    @property
    def wetness(self):
        return min(1., self.exposure_s/.5)

    def update(self, data):
        tip = data.site("paper_tip").xpos
        water = data.site("water_surface").xpos
        depth = water[2]-tip[2]
        self.immersed = depth > 0 and np.linalg.norm(tip[:2]-water[:2]) < .018
        self.depth_mm = 1000*depth if self.immersed else 0.
        if self.immersed:
            if self.first_wet_s is None:
                self.first_wet_s = data.time
            self.early_dip |= self.celsius(data.time) < THRESHOLD_C
            self.exposure_s += self.model.opt.timestep
            self.patch.rgba[:] = self.dry+(self.wet-self.dry)*self.wetness

    def grade(self, data):
        if self.early_dip:
            return False, "strip_dipped_below_threshold"
        if self.profile == "below":
            ok = data.time >= WINDOW_S-1e-8 and self.first_wet_s is None
            return ok, "held_dry_through_window" if ok else "monitoring_window_incomplete"
        if self.wetness < 1:
            return False, "dip_duration_incomplete"
        if data.site("paper_tip").xpos[2] < self.water+.01 or np.any(read_taxels(self.model,data)[:,:,2].sum(axis=1)<.1):
            return False, "strip_not_raised_for_readout"
        return True, "strip_dipped_at_temperature_and_raised"


def lab_scene(name, profile):
    scene = "dropper" if name == "dropper" else "test_strip"
    model = mj.MjModel.from_xml_path(str(Path(__file__).with_name(scene+"_scene.xml")))
    if scene == "test_strip":
        # Fixed, downward diagnostic camera surveyed against the center of the cup.
        camera = model.camera("mlx90640")
        stand = model.body("thermal_head")
        parent = model.body_quat[stand.id]
        rotation = np.empty(9)
        mj.mju_quat2Mat(rotation,parent)
        origin = np.array([.204,-.029,.174])
        model.cam_pos[camera.id] = rotation.reshape(3,3).T @ (origin - model.body_pos[stand.id])
        model.cam_quat[camera.id] = parent*[1,-1,-1,-1]
    data = mj.MjData(model)
    fixture = Dropper(model) if name=="dropper" else ThermalStrip(model,profile)
    pose = (.190,.046,.080,-16) if name=="dropper" else (.190,.046,.067,-12)
    data.qpos[:5] = np.radians([0,-47,38,69,-83])
    data.qpos[:5] = data.ctrl[:5] = solve_ik(model,data,pose[:3],pose[3])
    set_jaw_gap(model,data,66. if name=="dropper" else 55.)
    data.qpos[5:7] = data.ctrl[5:7]
    mj.mj_forward(model,data)
    return model,data,fixture
