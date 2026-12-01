"""Generate independent marked-container layouts; only the evaluator reads object IDs."""
from dataclasses import dataclass
from pathlib import Path

import mujoco
import numpy as np


HERE = Path(__file__).resolve().parent
GOAL = "검은 원 표시가 있는 통 하나만 트레이 안에 똑바로 세워 줘."
VISIBILITY = ("visible", "turned")
SPACING = ("open", "close")


@dataclass(frozen=True)
class EpisodeKey:
    seed: int
    visibility: str
    spacing: str


def reset(key):
    if key.visibility not in VISIBILITY or key.spacing not in SPACING:
        raise ValueError("Unknown scene stratum")
    rng = np.random.default_rng(key.seed)
    model = mujoco.MjModel.from_xml_path(str(HERE / "preview_scene.xml"))
    data = mujoco.MjData(model)
    # Randomize which location bears the circle. XML object handles stay private.
    jitter = rng.uniform(-0.006, 0.006, 2)
    x, y = np.array([0.217, 0.040]) + jitter
    separation = rng.uniform(.041, .045) if key.spacing == "close" else rng.uniform(.065, .075)
    side = rng.choice([-1, 1])
    heading = rng.choice([0.0, np.pi]) if key.visibility == "visible" else np.pi / 2
    trim_tones = rng.permutation([[.28, .32, .33, 1], [.48, .46, .42, 1]])
    for i in range(2):
        body = model.body(f"canister_{i + 1}")
        joint = body.jntadr[0]
        pos = model.jnt_qposadr[joint]
        yaw = heading + rng.uniform(-.10, .10)
        data.qpos[pos:pos + 7] = [x + side * (i - .5) * separation, y, .01437,
                                  np.cos(yaw / 2), 0., 0., np.sin(yaw / 2)]
        model.geom(f"lid_{i + 1}").rgba[:] = trim_tones[i]
    data.qpos[:7] = [*np.radians([0, -58, 32, 75, -83]), .010, .010]
    data.ctrl[:7] = data.qpos[:7]
    mujoco.mj_forward(model, data)
    return model, data


def terminal_grade(model, data, dwell_s=.5):
    """Privileged, terminal-only check. Advance a copy under the last motor command."""
    if dwell_s <= 0:
        raise ValueError("dwell_s must be positive")
    probe = mujoco.MjData(model)
    mujoco.mj_copyData(probe, model, data)
    target = model.geom("wall_1").id
    distractor = model.geom("wall_2").id
    tray = model.geom("tray_base").id
    pads = {model.geom(s + "_skin").id for s in ("left", "right")}
    # The visible tray walls bound the interior, measured in the tray base frame.
    inner = np.array([model.geom("tray_edge_east").pos[0] - model.geom("tray_edge_east").size[0],
                      model.geom("tray_edge_north").pos[1] - model.geom("tray_edge_north").size[1]])
    target_dof = model.jnt_dofadr[model.body("canister_1").jntadr[0]]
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
