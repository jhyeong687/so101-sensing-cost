"""Warm-container pilot. Mission properties belong only to the simulator and grader."""
from dataclasses import dataclass
from pathlib import Path

import mujoco
import numpy as np


HERE = Path(__file__).resolve().parent
GOAL = "따뜻한 통 하나만 트레이 안에 똑바로 세워 줘."
LEGEND = ("온도 표시 패치가 있는 통은 32 °C 이상에서 주황색, 27 °C 이하에서 회색이다. "
          "온도 표시가 없는 같은 모양의 통에는 온도와 무관한 회색 패치가 붙어 있다.")
VISIBILITY = ("labelled", "thermal_only")
SPACING = ("open", "close")


@dataclass(frozen=True)
class EpisodeKey:
    seed: int
    visibility: str
    spacing: str


@dataclass(frozen=True)
class Mission:
    """Evaluator/measurement-driver side only. No mission fields enter agent messages."""
    warm_index: int
    warm_C: float
    ambient_C: float

    @property
    def warm_body(self):
        return f"canister_{self.warm_index}"

    @property
    def surface_overrides(self):
        return {f"canister_{slot}": (self.warm_C if slot == self.warm_index else self.ambient_C, .94)
                for slot in (1, 2)}


def mission(key):
    if key.visibility not in VISIBILITY or key.spacing not in SPACING:
        raise ValueError("Unknown scene stratum")
    # Separate seed streams for temperatures, target identity, placement, and trim.
    identity = np.random.default_rng([key.seed, 1721])
    temp = np.random.default_rng([key.seed, 1723])
    return Mission(int(identity.integers(1, 3)), float(temp.uniform(36., 38.)), float(temp.uniform(21., 23.)))


def reset(key):
    task = mission(key)
    layout = np.random.default_rng([key.seed, 7919])
    trim = np.random.default_rng([key.seed, 7907])
    model = mujoco.MjModel.from_xml_path(str(HERE / "warm_scene.xml"))
    data = mujoco.MjData(model)
    x, y = np.array([.217, .035]) + layout.uniform(-.006, .006, 2)
    separation = layout.uniform(.041, .045) if key.spacing == "close" else layout.uniform(.065, .075)
    side = layout.choice([-1, 1])
    trim_tones = trim.permutation([[.28, .32, .33, 1], [.48, .46, .42, 1]])
    for i in range(2):
        slot = i + 1
        body = model.body(f"canister_{slot}")
        pos = model.jnt_qposadr[body.jntadr[0]]
        yaw = layout.uniform(-.2, .2)
        data.qpos[pos:pos + 7] = [x + side * (i - .5) * separation, y, .01437,
                                  np.cos(yaw / 2), 0., 0., np.sin(yaw / 2)]
        model.geom(f"lid_{slot}").rgba[:] = trim_tones[i]
        # Both cans have identical patch geometry and mass. Only the reversible
        # indicator coating changes colour, and only in the labelled stratum.
        temperature = task.surface_overrides[body.name][0]
        if key.visibility == "labelled" and temperature >= 32.:
            model.geom(f"patch_{slot}").rgba[:] = [.99, .27, .025, 1.]
    data.qpos[:7] = [*np.radians([0, -58, 32, 75, -83]), .010, .010]
    data.ctrl[:7] = data.qpos[:7]
    mujoco.mj_forward(model, data)
    return model, data


def terminal_grade(model, data, task, dwell_s=.5):
    """Privileged, terminal-only check. Advance a copy under the last motor command."""
    if dwell_s <= 0:
        raise ValueError("dwell_s must be positive")
    probe = mujoco.MjData(model)
    mujoco.mj_copyData(probe, model, data)
    warm = task.warm_index
    target = model.geom(f"wall_{warm}").id
    distractor = model.geom(f"wall_{3-warm}").id
    tray = model.geom("tray_base").id
    pads = {model.geom(s + "_skin").id for s in ("left", "right")}
    # The visible tray walls bound the interior, measured in the tray base frame.
    inner = np.array([model.geom("tray_edge_east").pos[0] - model.geom("tray_edge_east").size[0],
                      model.geom("tray_edge_north").pos[1] - model.geom("tray_edge_north").size[1]])
    target_dof = model.jnt_dofadr[model.body(task.warm_body).jntadr[0]]
    for _ in range(int(np.ceil(dwell_s / model.opt.timestep))):
        mujoco.mj_step(model, probe)
        R = probe.geom_xmat[tray].reshape(3, 3)
        def footprint(g):
            offset = R.T @ (probe.geom_xpos[g] - probe.geom_xpos[tray])
            radius = np.abs(R.T @ probe.geom_xmat[g].reshape(3, 3)) @ model.geom_size[g]
            return np.abs(offset[:2]), radius[:2]
        center, extent = footprint(target)
        if np.any(center + extent > inner):
            return False, "target_outside"
        other_center, other_extent = footprint(distractor)
        if np.all(other_center - other_extent < inner):
            return False, "distractor_overlaps_tray"
        if probe.geom_xmat[target, 8] < np.cos(np.radians(10)):
            return False, "tilted"
        contacts = [(int(c.geom1), int(c.geom2)) for c in probe.contact
                    if c.dist <= .0005 and target in (c.geom1, c.geom2)]
        if not any(tray in c for c in contacts):
            return False, "unsupported"
        if any(any(g in pads for g in c) for c in contacts):
            return False, "still_held"
        velocities = probe.qvel[target_dof:target_dof + 6]
        if np.linalg.norm(velocities[:3]) > .01 or np.linalg.norm(velocities[3:]) > .2:
            return False, "moving"
    return True, "success"
