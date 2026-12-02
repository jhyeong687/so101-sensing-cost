"""Private geometry, sensing and terminal-grader controls for the warm-container pilot."""
import sys
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import mujoco as mj
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "environment"))
from kinematics import solve_ik
from pilot import EpisodeKey, SPACING, VISIBILITY, mission, reset, terminal_grade, projected_box_overlaps_rect
from sensors import ThermalCamera

MASK = np.array([1, 1, 1, 0, 0, 0], np.uint8)


def marker_visible(model, data, cam_name, slot):
    cam, marker = model.camera(cam_name).id, model.geom(f"patch_{slot}").id
    ray = data.geom_xpos[marker] - data.cam_xpos[cam]
    if np.dot(data.geom_xmat[marker].reshape(3, 3)[:, 2], -ray) <= 0:
        return False
    xy = data.cam_xmat[cam].reshape(3, 3).T @ ray
    if xy[2] >= 0:
        return False
    pixel = xy[:2] / -xy[2] * model.cam_intrinsic[cam, :2] / model.cam_sensorsize[cam]
    if np.any(abs(pixel) >= .48):
        return False
    hit = np.array([-1], dtype=np.int32)
    mj.mj_ray(model, data, data.cam_xpos[cam], ray / np.linalg.norm(ray), MASK, True, -1, hit)
    return hit[0] == marker


def thermal_footprints(model, data, task):
    # This code may see object-associated ray hits. Only the 24x32 °C array
    # may be passed to an agent. Keep segmentation out of observation wrappers.
    sensor = ThermalCamera(model, seed=7149, surface_overrides=task.surface_overrides)
    for parity in (0, 1):
        sensor.capture_subpage(data, parity)
    s = sensor.subsample
    ids = sensor.ids.reshape(24, s, 32, s)
    counts, medians = [], []
    for slot in (1, 2):
        same = (ids >= 0) & (model.geom_bodyid[ids] == model.body(f"canister_{slot}").id)
        coverage = same.mean(axis=(1, 3))
        full_pixels = coverage >= .75
        counts.append(int(full_pixels.sum()))
        if counts[-1] < 2:
            raise AssertionError(f"Insufficient thermal footprint for canister {slot}")
        medians.append(float(np.median(sensor.frame[full_pixels])))
    difference = medians[task.warm_index - 1] - medians[2 - task.warm_index]
    assert difference > 7., (counts, medians, difference)
    return counts, difference


def check_pose_targets(model, data):
    initial = data.qpos.copy()
    for name in ("wall_1", "wall_2", "tray_base"):
        xy = data.geom(name).xpos[:2]
        for z in (.025, .075):
            try:
                q = solve_ik(model, data, [*xy, z], tilt_deg=-10.)
            except ValueError:
                q = solve_ik(model, data, [*xy, z], tilt_deg=-15.)
            assert np.isfinite(q).all()
    assert np.array_equal(data.qpos, initial)


def grader_controls(key):
    # Same scene + opposite assignments must grade opposite placed objects.
    for delivered in (1, 2):
        model, data = reset(key)
        task = mission(key)
        at = model.jnt_qposadr[model.body(f"canister_{delivered}").jntadr[0]]
        data.qpos[at:at+7] = [.205, -.076, .01837, 1., 0., 0., 0.]
        mj.mj_forward(model, data)
        mj.mj_step(model, data, nstep=180)
        assert terminal_grade(model, data, task)[0] == (task.warm_index == delivered)
        other = replace(task, warm_index=3-task.warm_index)
        assert terminal_grade(model, data, other)[0] == (other.warm_index == delivered)


def main():
    # A turned box outside the tray corner has intersecting bounding rectangles
    # without intersecting the tray itself. Both sides of the edge are tested.
    tray_inner = np.ones(2)
    projected_half_axes = .2 / np.sqrt(2) * np.array([[1, -1, 0], [1, 1, 0]])
    assert not projected_box_overlaps_rect(np.array([1.17, 1.17]), projected_half_axes, tray_inner)
    assert projected_box_overlaps_rect(np.array([1.12, 1.12]), projected_half_axes, tray_inner)
    layouts = rgb_diagnostic = 0
    min_pixels, min_gap = 768, np.inf
    warm_slots = set()
    for i in range(12):
        seed = 2026120101 + i
        for visibility in VISIBILITY:
            for spacing in SPACING:
                key = EpisodeKey(seed, visibility, spacing)
                task = mission(key)
                warm_slots.add(task.warm_index)
                model, data = reset(key)
                assert all(any(marker_visible(model, data, c, s) for c in ("rgb_scene_left", "rgb_scene_right"))
                           for s in (1, 2))
                color = [model.geom(f"patch_{s}").rgba.copy() for s in (1, 2)]
                if visibility == "labelled":
                    assert color[task.warm_index-1][0] > .9 and color[2-task.warm_index][0] < .5
                    rgb_diagnostic += 1
                else:
                    assert np.array_equal(*color)
                # Counterfactual swap controls for correlated hue, shape and placement.
                opposite = replace(task, warm_index=3-task.warm_index)
                with patch("pilot.mission", return_value=opposite):
                    twin, other = reset(key)
                assert np.array_equal(data.qpos, other.qpos)
                assert np.array_equal(model.geom_size, twin.geom_size)
                equal = (model.geom_rgba == twin.geom_rgba).all(axis=1)
                changed = set(np.flatnonzero(~equal))
                permitted = {model.geom("patch_1").id, model.geom("patch_2").id} if visibility == "labelled" else set()
                assert changed == permitted
                counts, difference = thermal_footprints(model, data, task)
                min_pixels = min(min_pixels, *counts)
                min_gap = min(min_gap, difference)
                assert not terminal_grade(model, data, task)[0]
                check_pose_targets(model, data)
                layouts += 1
    assert warm_slots == {1, 2}
    grader_controls(EpisodeKey(2026120101, "thermal_only", "close"))
    print(f"{layouts} paired layouts ({rgb_diagnostic} RGB-indicative + {layouts-rgb_diagnostic} thermal-only); "
          f"{layouts*6} geometric IK targets. Both container patches visible from a side RGB in all starts.")
    print(f"32x24 thermal: >= {min_pixels} pixels/container with >=75% footprint; "
          f"minimum warm–ambient median gap {min_gap:.2f} °C. All counterfactual + terminal controls passed.")


if __name__ == "__main__":
    main()
