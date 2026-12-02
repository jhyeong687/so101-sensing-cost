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
SAMPLES = ("fixture", "can", "vial")
HANDLING_RULE = "운반하는 용기의 원래 형태를 유지한다."


@dataclass(frozen=True)
class EpisodeKey:
    seed: int
    visibility: str
    spacing: str
    sample: str = "fixture"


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
    if key.visibility not in VISIBILITY or key.spacing not in SPACING or key.sample not in SAMPLES:
        raise ValueError("Unknown scene stratum")
    # Separate seed streams for temperatures, target identity, placement, and trim.
    identity = np.random.default_rng([key.seed, 1721])
    temp = np.random.default_rng([key.seed, 1723])
    return Mission(int(identity.integers(1, 3)), float(temp.uniform(36., 38.)), float(temp.uniform(21., 23.)))


def reset(key):
    task = mission(key)
    layout = np.random.default_rng([key.seed, 7919])
    trim = np.random.default_rng([key.seed, 7907])
    scene = "warm" if key.sample == "fixture" else key.sample
    model = mujoco.MjModel.from_xml_path(str(HERE / f"{scene}_scene.xml"))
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
        data.qpos[pos:pos + 7] = [x + side * (i - .5) * separation, y, .01437 if key.sample == "fixture" else .01937,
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


def cylinder_extent(radius, halfheight, axis):
    """Support radii of a tilted right cylinder along tray x/y."""
    u = np.asarray(axis)[:2]
    return radius * np.sqrt(np.maximum(0., 1. - u*u)) + halfheight * np.abs(u)


def projected_box_overlaps_rect(center, half_axes, inner):
    """Exact positive-area overlap of a projected oriented box and tray interior."""
    # An orthographic box projection is a centrally symmetric polygon generated
    # by the three projected half-axes. Test normals of its edges and the tray edges.
    normals = np.column_stack((-half_axes[1], half_axes[0]))
    normals = np.concatenate((np.eye(2), normals[np.linalg.norm(normals, axis=1) > 1e-12]))
    span = np.abs(normals) @ inner + np.abs(normals @ half_axes).sum(axis=1)
    return bool(np.all(np.abs(normals @ center) < span))


def cylinder_overlaps_rect(center, axis, radius, half, inner):
    """Convex 2D intersection of a projected finite cylinder and a tray rectangle."""
    center = np.asarray(center)[:2]
    if abs(axis[2]) > 1.-1e-12:
        return np.linalg.norm(np.maximum(abs(center)-inner, 0.)) <= radius
    # GJK uses the support function of the projected disk swept along its axial segment.
    # A convex set's projection has the same support as the 3D set in an in-plane direction.
    def support(direction):
        v = np.r_[direction, 0.]
        axial = np.dot(v, axis)
        radial = v - axial*axis
        radial /= max(np.linalg.norm(radial), 1e-15)
        return center + radius*radial[:2] + half*np.sign(axial)*axis[:2] + np.sign(direction)*inner

    def closest_edge(a, b):
        line = b-a
        t = np.clip(-np.dot(a,line)/max(np.dot(line,line), 1e-30), 0., 1.)
        return a + t*line, ([a] if t == 0. else [b] if t == 1. else [a,b])

    def cross(a, b):
        return a[0]*b[1] - a[1]*b[0]

    points = [support(np.array([1., 0.]))]
    near = points[0]
    for _ in range(32):
        if np.linalg.norm(near) < 1e-9:
            return True
        new = support(-near)
        if np.dot(new, -near) < -1e-12:
            return False
        points = points + [new]
        if len(points) == 3:
            edges = list(zip(points, points[1:] + points[:1]))
            signs = [cross(b - a, -a) for a,b in edges]
            if min(signs) >= -1e-14 or max(signs) <= 1e-14:
                return True
            near, points = min((closest_edge(a,b) for a,b in edges), key=lambda pair: np.dot(pair[0],pair[0]))
        else:
            near, points = closest_edge(*points)
    return np.linalg.norm(near) < 1e-7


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
    # Both the aggregate body and its mobile shell panels belong to one item.
    target_root = model.body(task.warm_body).id
    target_geoms = set(np.flatnonzero(model.body_rootid[model.geom_bodyid] == target_root))
    yielding = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, f"shell_slide_{warm}_00") >= 0
    if yielding:
        for slot in (warm, 3-warm):
            q = [model.joint(f"shell_slide_{slot}_{n:02d}").qposadr[0] for n in range(12)]
            if np.any(model.qpos_spring[q] > .0004):
                return False, "target_deformed" if slot == warm else "distractor_deformed"
    # The visible tray walls bound the interior, measured in the tray base frame.
    inner = np.array([model.geom("tray_edge_east").pos[0] - model.geom("tray_edge_east").size[0],
                      model.geom("tray_edge_north").pos[1] - model.geom("tray_edge_north").size[1]])
    cylinder = model.geom_type[target] == mujoco.mjtGeom.mjGEOM_CYLINDER
    if cylinder:
        r, half, center_z = (.016, .0277, .0007) if yielding else (.01235, .0287, .0017)
    target_dof = model.jnt_dofadr[model.body(task.warm_body).jntadr[0]]
    for _ in range(int(np.ceil(dwell_s / model.opt.timestep))):
        mujoco.mj_step(model, probe)
        mujoco.mj_forward(model, probe)
        R = probe.geom_xmat[tray].reshape(3, 3)
        def footprint(g):
            rot = R.T @ probe.geom_xmat[g].reshape(3, 3)
            axis = rot[:, 2]
            if cylinder:
                root = int(model.body_rootid[model.geom_bodyid[g]])
                center = R.T @ (probe.xpos[root] - probe.geom_xpos[tray]) + center_z*axis
                extent = cylinder_extent(r, half, axis)
            else:
                center = R.T @ (probe.geom_xpos[g] - probe.geom_xpos[tray])
                extent = (np.abs(rot) @ model.geom_size[g])[:2]
            return center[:2], extent, rot
        center, extent, target_rot = footprint(target)
        if np.any(abs(center) + extent > inner):
            return False, "target_outside"
        center, extent, rot = footprint(distractor)
        if np.all(abs(center) - extent < inner):
            overlaps = (cylinder_overlaps_rect(center, rot[:, 2], r, half, inner) if cylinder else
                        projected_box_overlaps_rect(center, rot[:2] * model.geom_size[distractor], inner))
            if overlaps:
                return False, "distractor_overlaps_tray"
        if target_rot[2, 2] < np.cos(np.radians(10)):
            return False, "tilted"
        contacts = [(int(c.geom1), int(c.geom2)) for c in probe.contact
                    if c.dist <= .0005 and (c.geom1 in target_geoms or c.geom2 in target_geoms)]
        if not any(tray in c for c in contacts):
            return False, "unsupported"
        if any(any(g in pads for g in c) for c in contacts):
            return False, "still_held"
        velocities = probe.qvel[target_dof:target_dof + 6]
        if np.linalg.norm(velocities[:3]) > .01 or np.linalg.norm(velocities[3:]) > .2:
            return False, "moving"
    return True, "success"
