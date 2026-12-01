"""Render the assembled sensor rig and the open gripper with MuJoCo."""
from pathlib import Path

import mujoco as mj
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def render_view(renderer, data, options, eye, target, up, half_fov_tangent):
    renderer.update_scene(data, scene_option=options)
    forward = np.asarray(target, dtype=float) - eye
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, up)
    right /= np.linalg.norm(right)
    for camera in renderer.scene.camera:
        camera.pos[:] = eye
        camera.forward[:] = forward
        camera.up[:] = np.cross(right, forward)
        camera.frustum_top = camera.frustum_near * half_fov_tangent
        camera.frustum_bottom = -camera.frustum_top
    return Image.fromarray(renderer.render())


def main():
    out = ROOT / "preview"
    out.mkdir(exist_ok=True)
    model = mj.MjModel.from_xml_path(str(ROOT / "environment" / "preview_scene.xml"))
    data = mj.MjData(model)
    data.qpos[:7] = [*np.radians([0, -68, 52, 22, -87]), 0., 0.]
    mj.mj_forward(model, data)
    options = mj.MjvOption()
    options.geomgroup[3:] = 0
    options.sitegroup[:] = 0
    mount = data.body("r5_mount")
    rotation = mount.xmat.reshape(3, 3)
    with mj.Renderer(model, height=576, width=960) as renderer:
        render_view(renderer, data, options, np.array([1., -.85, .63]),
                    [.18, -.055, .165], [0., 0., 1.], .31).save(out / "robot.png")
        render_view(renderer, data, options, mount.xpos + rotation @ [.21, -.25, .115],
                    mount.xpos + rotation @ [0., -.027, .023], rotation[:, 2], .285).save(out / "gripper.png")
    paired = Image.new("RGB", (1280, 360))
    with mj.Renderer(model, height=360, width=640) as renderer:
        for i, view in enumerate(("rgb_scene_left", "rgb_scene_right")):
            renderer.update_scene(data, camera=view, scene_option=options)
            paired.paste(Image.fromarray(renderer.render()), (640 * i, 0))
    paired.save(out / "side-cameras.png")


if __name__ == "__main__":
    main()
