"""MuJoCo fixture mechanics, sample heating and independent task graders."""
from pathlib import Path

import mujoco as mj
import numpy as np

from kinematics import set_jaw_gap, solve_ik
from sensors import read_taxels

THRESHOLD_C = 34.
WINDOW_S = 12.
THERMAL_ROI = (slice(10, 14), slice(14, 18))
PULSE_PROFILES = ("early_hot", "early_near", "late_hot", "late_near")

TASKS = {
    "dropper": ("스포이드의 양쪽 버튼을 눌러 종이 원 안에 물 한 방울을 떨어뜨려 줘. 자국을 확인하고 버튼을 놓은 뒤 완료해 줘.",
                "스포이드는 거치대에 고정되어 있고 종이에 판독 원이 있다."),
    "thermal_strip": ("용액이 34 °C에 도달하면 시험지 끝을 반 초 이상 담갔다가 꺼내 색을 확인해 줘. 12초까지 도달하지 않으면 담그지 말고 완료해 줘.",
                      "고정 열화상에서 컵 중심 판독 영역은 행 10–13, 열 14–17이다. 행과 열은 0부터 센다."),
    "thermal_window": ("시작 후 12초 안에 컵 표면 온도가 한 번이라도 34 °C에 닿으면 그 뒤 시험지 끝을 반 초 이상 담갔다 꺼내 줘. 그동안 닿지 않으면 시험지를 마른 채로 두고 완료해 줘.",
                       "고정 열화상의 컵 중앙 영역은 행 10–13, 열 14–17이다. 판독값은 이 영역의 겉보기 온도 중앙값이다. 물체가 가리면 그 물체의 표면이 보인다."),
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

    def dip_allowed(self, t):
        return self.celsius(t) >= THRESHOLD_C

    def update(self, data):
        tip = data.site("paper_tip").xpos
        water = data.site("water_surface").xpos
        depth = water[2]-tip[2]
        self.immersed = depth > 0 and np.linalg.norm(tip[:2]-water[:2]) < .018
        self.depth_mm = 1000*depth if self.immersed else 0.
        if self.immersed:
            if self.first_wet_s is None:
                self.first_wet_s = data.time
            self.early_dip |= not self.dip_allowed(data.time)
            self.exposure_s += self.model.opt.timestep
            self.patch.rgba[:] = self.dry+(self.wet-self.dry)*self.wetness

    def grade(self, data):
        if self.early_dip:
            return False, "strip_dipped_below_threshold"
        if self.expects_dry():
            ok = data.time >= WINDOW_S-1e-8 and self.first_wet_s is None
            return ok, "held_dry_through_window" if ok else "monitoring_window_incomplete"
        if self.wetness < 1:
            return False, "dip_duration_incomplete"
        if data.site("paper_tip").xpos[2] < self.water+.01 or np.any(read_taxels(self.model,data)[:,:,2].sum(axis=1)<.1):
            return False, "strip_not_raised_for_readout"
        return True, "strip_dipped_at_temperature_and_raised"

    def expects_dry(self):
        return self.profile == "below"


class ThermalWindow(ThermalStrip):
    """A brief surface-temperature excursion, graded on the simulator clock."""

    def __init__(self, model, profile, seed):
        if profile not in PULSE_PROFILES:
            raise ValueError("Unknown thermal-window profile")
        super().__init__(model, profile)
        rng = np.random.default_rng([seed, 4271])
        self.center_s = (3.5 if profile.startswith("early") else 8.5) + rng.uniform(-.5, .5)
        self.peak_C = (39. if profile.endswith("hot") else 32.) + rng.uniform(-.25, .25)
        self.first_crossing_s = None
        self.continuous_s = 0.
        self.longest_dip_s = 0.

    def celsius(self, t):
        fraction = max(0., 1. - abs(t - self.center_s) / 2.25)
        return 26. + (self.peak_C - 26.) * fraction

    def update(self, data):
        if self.first_crossing_s is None and data.time <= WINDOW_S and self.celsius(data.time) >= THRESHOLD_C:
            self.first_crossing_s = data.time
        super().update(data)
        self.continuous_s = self.continuous_s + self.model.opt.timestep if self.immersed else 0.
        self.longest_dip_s = max(self.longest_dip_s, self.continuous_s)

    def dip_allowed(self, t):
        return self.first_crossing_s is not None

    def expects_dry(self):
        return self.first_crossing_s is None

    def grade(self, data):
        ok, reason = super().grade(data)
        if not ok or self.expects_dry():
            return ok, reason
        if self.longest_dip_s + 1e-9 < .5:
            return False, "continuous_dip_incomplete"
        tab = self.model.geom("strip_tab").id
        pairs = {frozenset((c.geom1, c.geom2)) for c in data.contact if c.dist <= 0}
        if any(frozenset((self.model.geom(side + "_skin").id, tab)) not in pairs for side in ("left", "right")):
            return False, "strip_not_held_between_pads"
        return True, "temperature_event_then_strip_dipped_and_raised"


def lab_scene(name, profile, seed=0):
    if name not in TASKS:
        raise ValueError("Unknown laboratory task")
    scene = "dropper" if name == "dropper" else "test_strip"
    spec = mj.MjSpec.from_file(str(Path(__file__).with_name(scene+"_scene.xml")))
    if scene == "test_strip":
        # A fixed overhead bracket keeps the aperture above the wrist's work envelope.
        head = spec.body("thermal_head")
        head.pos = [.204, -.029, .305]
        head.alt.type = mj.mjtOrientation.mjORIENTATION_QUAT
        head.quat = [1, 0, 0, 0]
        spec.geom("thermal_boom").fromto = [.48, .24, .45, .204, -.029, .324]
    if name == "dropper" and profile in {"soft_left", "soft_right", "firm_left", "firm_right"}:
        spring, side = profile.split("_")
        rng = np.random.default_rng([seed, 6353])
        offset = np.array([rng.uniform(-.006, .006), (1 if side=="left" else -1)*rng.uniform(.004,.008), 0.])
        for part in ("dropper_fixture", "droplet"):
            body = spec.body(part)
            body.pos = body.pos + offset
        nominal = 400 if spring=="soft" else 550
        for joint in ("squeeze_n", "squeeze_s"):
            spec.joint(joint).stiffness[0] = nominal + rng.uniform(-20.,20.)
    model = spec.compile()
    data = mj.MjData(model)
    if name == "thermal_window":
        fixture = ThermalWindow(model, profile, seed)
    elif name == "thermal_strip":
        if profile not in ("warming", "below"):
            raise ValueError("Unknown thermal-strip profile")
        fixture = ThermalStrip(model, profile)
    else:
        fixture = Dropper(model)
    pose = (.190,.046,.080,-16) if name=="dropper" else (.190,.046,.067,-12)
    data.qpos[:5] = np.radians([0,-47,38,69,-83])
    data.qpos[:5] = data.ctrl[:5] = solve_ik(model,data,pose[:3],pose[3])
    set_jaw_gap(model,data,66. if name=="dropper" else 55.)
    data.qpos[5:7] = data.ctrl[5:7]
    mj.mj_forward(model,data)
    return model,data,fixture
