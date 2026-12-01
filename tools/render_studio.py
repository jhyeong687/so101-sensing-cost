"""Render one studio illustration from the installed MuJoCo geometry using Blender Cycles."""
import argparse
from pathlib import Path
import tempfile

import bpy
import mujoco as mj
import numpy as np
from mathutils import Matrix, Vector
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
PALETTE = {
    "carbon": (.024, .029, .033), "gunmetal": (.082, .092, .103),
    "jaw_shell": (.049, .060, .066), "graphite": (.023, .028, .031),
    "bracket": (.037, .043, .050), "camera_frame": (.025, .030, .034),
    "bench": (.39, .437, .465), "camera": (.052, .061, .068),
    "sensor": (.013, .018, .022), "glass": (.009, .012, .014),
    "lens": (.014, .044, .053), "lime_inlay": (.26, .60, .006),
}
ROUGHNESS = {"gunmetal": .32, "glass": .13, "lens": .12, "carbon": .39, "bench": .67, "jaw_shell": .42}
METALLIC = {"gunmetal": .5, "graphite": .25, "lens": .43}
OFF_BENCH_PARTS = ("rgb_", "thermal_", "mic_", "audio_", "left_sa26", "right_sa26")


def material(name, rgba, cache):
    color = PALETTE.get(name, tuple(float(channel) * .67 for channel in rgba[:3]))
    key = name, color
    if key not in cache:
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        shader = mat.node_tree.nodes.get("Principled BSDF")
        shader.inputs["Base Color"].default_value = (*color, 1)
        shader.inputs["Roughness"].default_value = ROUGHNESS.get(name, .45)
        shader.inputs["Metallic"].default_value = METALLIC.get(name, 0)
        cache[key] = mat
    return cache[key]


def import_geometry(model, data, view):
    materials = {}
    for i in range(model.ngeom):
        name = mj.mj_id2name(model, mj.mjtObj.mjOBJ_GEOM, i) or "geom"
        if model.geom_group[i] >= 3 or (view == "gripper" and name.startswith(OFF_BENCH_PARTS)):
            continue
        pos = data.geom_xpos[i]
        size = model.geom_size[i]
        geom_type = mj.mjtGeom(int(model.geom_type[i]))
        if geom_type == mj.mjtGeom.mjGEOM_MESH:
            index = model.geom_dataid[i]
            start = model.mesh_vertadr[index]
            vertices = model.mesh_vert[start:start + model.mesh_vertnum[index]]
            start = model.mesh_faceadr[index]
            faces = model.mesh_face[start:start + model.mesh_facenum[index]]
            mesh = bpy.data.meshes.new(name)
            mesh.from_pydata(vertices.tolist(), [], faces.tolist())
            mesh.update()
            obj = bpy.data.objects.new(name, mesh)
            bpy.context.collection.objects.link(obj)
        elif geom_type in (mj.mjtGeom.mjGEOM_BOX, mj.mjtGeom.mjGEOM_PLANE):
            bpy.ops.mesh.primitive_cube_add(size=2)
            obj = bpy.context.object
            if geom_type == mj.mjtGeom.mjGEOM_PLANE:
                obj.scale = (200, 200, .02)
                pos = pos - np.array([0, 0, .02])
            else:
                obj.scale = size[:3]
        elif geom_type in (mj.mjtGeom.mjGEOM_CYLINDER, mj.mjtGeom.mjGEOM_CAPSULE):
            bpy.ops.mesh.primitive_cylinder_add(vertices=40, radius=size[0], depth=2 * size[1])
            obj = bpy.context.object
        elif geom_type == mj.mjtGeom.mjGEOM_SPHERE:
            bpy.ops.mesh.primitive_uv_sphere_add(radius=size[0])
            obj = bpy.context.object
        else:
            raise ValueError(f"Unsupported visible geom {name}: {geom_type}")
        obj.name = name
        obj.rotation_mode = "QUATERNION"
        obj.rotation_quaternion = Matrix(data.geom_xmat[i].reshape(3, 3).tolist()).to_quaternion()
        obj.location = pos
        mat_index = model.geom_matid[i]
        mat_name = model.material(mat_index).name if mat_index >= 0 else name
        rgba = model.mat_rgba[mat_index] if mat_index >= 0 else model.geom_rgba[i]
        obj.data.materials.append(material(mat_name, rgba, materials))


def add_softbox(scene, name, location, target, power, size, color):
    light = bpy.data.lights.new(name, "AREA")
    light.energy, light.shape, light.size, light.color = power, "DISK", size, color
    obj = bpy.data.objects.new(name, light)
    scene.collection.objects.link(obj)
    obj.location = location
    obj.rotation_euler = (Vector(target) - Vector(location)).to_track_quat("-Z", "Y").to_euler()


def add_camera(scene, data, view):
    camera = bpy.data.cameras.new("Camera")
    camera.type = "ORTHO"
    camera.clip_start, camera.lens = .001, 52
    obj = bpy.data.objects.new("Camera", camera)
    scene.collection.objects.link(obj)
    scene.camera = obj
    if view == "gripper":
        mount = data.body("r5_mount")
        rotation = mount.xmat.reshape(3, 3)
        pos = mount.xpos + rotation @ [.24, -.27, .13]
        target = mount.xpos + rotation @ [.002, -.026, .023]
        up = rotation[:, 2]
        camera.ortho_scale = .243
    else:
        pos = np.array([1., -.83, .66])
        target = np.array([.180, -.055, .165])
        up = np.array([0., 0., 1.])
        camera.ortho_scale = 1.13
    forward = target - pos
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, up)
    right /= np.linalg.norm(right)
    transform = np.identity(4)
    transform[:3, :3] = np.column_stack((right, np.cross(right, forward), -forward))
    transform[:3, 3] = pos
    obj.matrix_world = Matrix(transform.tolist())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("view", choices=("robot", "gripper"))
    parser.add_argument("--output-dir", type=Path, default=ROOT / "docs" / "media")
    parser.add_argument("--width", type=int, default=1680)
    args = parser.parse_args()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    model = mj.MjModel.from_xml_path(str(ROOT / "environment" / "preview_scene.xml"))
    data = mj.MjData(model)
    data.qpos[:7] = [*np.radians([0, -68, 52, 22, -87]), 0., 0.]
    mj.mj_forward(model, data)
    import_geometry(model, data, args.view)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 40
    scene.cycles.max_bounces = 5
    scene.cycles.use_denoising = True
    scene.render.threads_mode = "FIXED"
    scene.render.threads = 8
    world = bpy.data.worlds.new("Studio")
    scene.world = world
    world.use_nodes = True
    background = world.node_tree.nodes.get("Background")
    background.inputs[0].default_value = (.56, .61, .67, 1)
    background.inputs[1].default_value = .28
    add_softbox(scene, "Large key", (.6, .45, .83), (.15, 0, .14), 9, .58, (.96, .98, 1))
    add_softbox(scene, "Strip", (-.40, -.58, .63), (.16, 0, .13), 11, .42, (.82, .90, 1))
    add_softbox(scene, "Front fill", (.7, -.23, .44), (.17, 0, .12), 4, .42, (1, .93, .83))
    add_camera(scene, data, args.view)
    scene.render.resolution_x = args.width
    scene.render.resolution_y = round(args.width / 1.70)
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = "AgX"
    scene.render.image_settings.file_format = "PNG"
    args.output_dir.mkdir(parents=True, exist_ok=True)
    output = args.output_dir / (args.view + ".webp")
    with tempfile.TemporaryDirectory() as stage:
        image_file = Path(stage) / (args.view + ".png")
        scene.render.filepath = str(image_file)
        bpy.ops.render.render(write_still=True)
        with Image.open(image_file) as image:
            image.convert("RGB").save(output, quality=91, method=6)
    profile = (ROOT / "environment" / "gripper" / "profile.txt").read_text().strip()
    print(f"Rendered {output} using {profile} geometry.")


if __name__ == "__main__":
    main()
