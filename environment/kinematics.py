"""Cartesian target for a five-axis arm, using the midpoint of the two pad frames."""
import numpy as np
import mujoco as mj

ARM = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")
PADS = ("left_sensor_frame", "right_sensor_frame")


def tcp_pose(data):
    left, right = (data.site(name) for name in PADS)
    midpoint = (left.xpos + right.xpos) / 2
    # Tilt is departure from vertical in the plane in which the arm bends.
    # Rotation of a pad about its own longitudinal axis leaves that axis invariant.
    radial_angle = np.arctan2(midpoint[1], midpoint[0] - .0388353)
    radial = np.array([np.cos(radial_angle), np.sin(radial_angle), 0.])
    longitudinal = left.xmat.reshape(3, 3)[:, 1]
    tilt = np.arctan2(longitudinal @ radial, longitudinal[2])
    return midpoint, tilt


def solve_ik(model, data, xyz_m, tilt_deg=0., wrist_roll_deg=-87.2):
    """Return five position-servo targets in radians. Reject unreachable targets.

    Tilt is pad longitudinal-axis tilt about the arm's horizontal tangential
    axis. Wrist roll is the actuator angle. This is a kinematic target, with
    swept collision/speed constraints to be enforced by the execution layer.
    Input data is untouched. Robot base frame and MuJoCo world frame coincide.
    """
    target = np.r_[xyz_m, np.radians([tilt_deg, wrist_roll_deg])]
    if target.shape != (5,) or not np.isfinite(target).all():
        raise ValueError("Expected XYZ in metres and two finite angles in degrees")
    arm_indices = [model.joint(j).qposadr[0] for j in ARM]
    bounds = np.asarray([model.joint(j).range for j in ARM])
    work = mj.MjData(model)
    work.qpos[:] = data.qpos
    q = work.qpos[arm_indices].copy()
    weights = np.array([1., 1., 1., .08, .08])

    def features(q_try):
        work.qpos[arm_indices] = q_try
        mj.mj_kinematics(model, work)
        mid, tilt = tcp_pose(work)
        return np.r_[mid, tilt, q_try[-1]]

    def wrapped(v):
        v[3:] = (v[3:] + np.pi) % (2 * np.pi) - np.pi
        return v

    for _ in range(100):
        pose = features(q)
        delta = wrapped(target - pose)
        if np.linalg.norm(delta[:3]) < .00045 and max(abs(delta[3:])) < np.radians(.4):
            return q
        h = .00008
        jac = np.column_stack([wrapped(features(q + shift) - pose) / h for shift in h * np.eye(5)])
        jac *= weights[:, None]
        update = np.linalg.solve(jac.T @ jac + .0015**2 * np.eye(5), jac.T @ (weights * delta))
        q = np.clip(q + update / max(1., np.linalg.norm(update) / .18), bounds[:, 0], bounds[:, 1])
    raise ValueError(f"IK target outside tolerance: {np.round(delta[:3]*1000, 1)} mm")


def set_jaw_gap(model, data, gap_mm):
    """Command the distance between the two central pad crowns, in millimetres."""
    if not np.isfinite(gap_mm) or not 10.414 <= gap_mm <= 82.414:
        raise ValueError("Gripper gap must be 10.414–82.414 mm")
    for name in ("jaw_left", "jaw_right"):
        data.ctrl[model.actuator(name).id] = (82.414 - gap_mm) * .0005
