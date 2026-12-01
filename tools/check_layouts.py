"""Development-only geometry audit. No ground-truth queries are available to the agent."""
import sys
from pathlib import Path

import mujoco as mj
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "environment"))
from kinematics import solve_ik
from pilot import EpisodeKey, SPACING, VISIBILITY, reset, terminal_grade


def marker_visible(model, data, camera):
    cam = model.camera(camera).id
    marker = model.geom("printed_disc").id
    origin = data.cam_xpos[cam]
    ray = data.geom_xpos[marker] - origin
    axis = data.geom_xmat[marker].reshape(3, 3)[:, 2]
    if np.dot(axis, -ray) <= 0:
        return False
    xy = data.cam_xmat[cam].reshape(3, 3).T @ ray
    if xy[2] >= 0:
        return False
    image = xy[:2] / (-xy[2]) * model.cam_intrinsic[cam, :2] / model.cam_sensorsize[cam]
    if np.any(abs(image) >= .48):
        return False
    hit = np.array([-1], dtype=np.int32)
    ray = ray / np.linalg.norm(ray)
    mj.mj_ray(model, data, origin, ray, np.array([1, 1, 1, 0, 0, 0], np.uint8), True,
              -1, hit)
    return hit[0] == marker


def has_inspection_pose(model, data):
    # Geometric existence test only; a valid path to the pose is a separate question.
    start = data.qpos[:5].copy()
    rng = np.random.default_rng(73891)
    base = model.body("base").id
    try:
        for angles in rng.uniform([-65, -70, -40, 5, -145], [65, 20, 78, 90, 145], size=(1500, 5)):
            data.qpos[:5] = np.radians(angles)
            mj.mj_forward(model, data)
            if not marker_visible(model, data, "wrist_rgb"):
                continue
            if all(base not in model.body_rootid[model.geom_bodyid[[c.geom1, c.geom2]]]
                   for c in data.contact):
                return True
        return False
    finally:
        data.qpos[:5] = start
        mj.mj_forward(model, data)


def main():
    results = []
    for vi, visibility in enumerate(VISIBILITY):
        for si, spacing in enumerate(SPACING):
            for i in range(3):
                key = EpisodeKey(2026120101 + 6*vi + 3*si + i, visibility, spacing)
                model, data = reset(key)
                visible = any(marker_visible(model, data, camera) for camera in ("rgb_scene_left", "rgb_scene_right"))
                if visible != (visibility == "visible"):
                    raise AssertionError((key, visible))
                base_q = data.qpos[:5].copy()
                for g in ("wall_1", "wall_2", "tray_base"):
                    xy = data.geom(g).xpos[:2]
                    for z in (.025, .075):
                        try:
                            q = solve_ik(model, data, [*xy, z], tilt_deg=-10.)
                        except ValueError:
                            q = solve_ik(model, data, [*xy, z], tilt_deg=-15.)
                        assert np.isfinite(q).all()
                assert np.array_equal(base_q, data.qpos[:5])
                assert not terminal_grade(model, data)[0]
                if visibility == "turned":
                    assert has_inspection_pose(model, data), key
                results.append((key, visible))
    # Independent positive control. This sets an evaluator fixture, not an episode outcome.
    model, data = reset(results[0][0])
    dadr = model.jnt_qposadr[model.body("canister_1").jntadr[0]]
    data.qpos[dadr:dadr+7] = [.205, -.076, .01837, 1., 0., 0., 0.]
    mj.mj_forward(model, data)
    mj.mj_step(model, data, nstep=180)
    assert terminal_grade(model, data) == (True, "success")
    print(f"{len(results)} layouts; {sum(v for _,v in results)} visible from a fixed camera; "
          f"{len(results)*6} IK targets. Positive/negative evaluator controls passed.")


if __name__ == "__main__":
    main()
