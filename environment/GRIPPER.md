# R4 parallel gripper

The two tapered jaws slide along a rail. The right-hand exterior in the inspection view shows the rectangular cable window and the holes around it. The central pinion sits between the opposing racks. Both PaXini pads face inward. The single pale-green stroke on each exterior jaw stays clear of the sensing surface.

![R4 assembled gripper](../docs/media/gripper.webp)

## Visual geometry

The site and the local workstation use six aligned, meter-scale R4 CAD exports. They replace the two block jaws, rail, servo plate, support and circular gear in the source environment. `tools/prepare_gripper.py` verifies all six SHA-256 hashes before installing exact CAD. The triangle meshes are visual-only. MuJoCo uses separate pad contact geometry, link inertias and slide actuators.

On a fresh public checkout, run the following once to prepare the independently drawn, lower-detail public schematic. Running it again retains an existing complete installation.

```sh
python tools/prepare_gripper.py
```

To use the full geometry with your own authorized, aligned R4 export set, run the following instead, or run it to upgrade the schematic.

```sh
python tools/prepare_gripper.py --cad-dir "/path/to/aligned/meshes"
```

The input directory must contain `left_rack.stl`, `right_rack.stl`, `rail.stl`, `pinion.stl`, `servo_plate.stl` and `support.stl`. Millimeter-scale print files require an assembly-frame conversion and will fail the checksum check. The profile is recorded in `environment/gripper/profile.txt` as `r4-cad` or `public-schematic`. Record this value with new camera captures because the visible geometry differs.

The R4 uses the ggao50 mechanism. Its upstream revision has no explicit redistribution license. The aligned original and modified meshes stay in the ignored `environment/gripper/` directory. The site publishes rendered views. [Original gripper and mechanical attribution](https://github.com/ggao50/SO101-Parallel-Gripper/tree/b0614b72c62e3891b1f7faa8b06c6eb3d490a9c2) · [SO-ARM101 reference models](https://github.com/TheRobotStudio/SO-ARM100/tree/main/STEP/SO101) · [MuJoCo Menagerie SO-101](https://github.com/google-deepmind/mujoco_menagerie/tree/370c43965323c0944b433b202aac5058b5f907a9/robotstudio_so101)

## Inspection and transfer to hardware

Run this command from the project root after installing the project dependencies. It renders the overview, open-jaw close-up and left/right sensor views directly from the current MuJoCo model.

```sh
python tools/preview_rig.py
```

The two modeled slides travel 0–36 mm each. The curved pad crowns give 82.414 mm nominal clearance at full opening and 10.414 mm at full closure. Motor commands on the bench require the measured encoder-to-opening map. Record the actual separation in both directions to measure backlash, approach a gauge block to zero each pad, and check that equal closing commands produce equal measured jaw travel. The single physical pinion drives two racks. The model commands two matching slide targets and uses the pad meshes for contact. Gear-tooth contact, motor backlash and printed-part compliance require bench measurements before force or slip predictions can be transferred.

The CAD meshes leave mass, inertia, pad pose, jaw travel, actuator limits and collision masks equal across the two visual profiles. The motion study should fix one visual profile for every comparison arm. Assembly drawings and the shaded studio views show the robot geometry. Actual model-input RGB and depth come from MuJoCo sensor cameras.

## Reproduce the two studio views

The published studio views use the `r4-cad` profile. The same renderer accepts the public schematic. Read the profile from `environment/gripper/profile.txt` to identify which one will be rendered. A separate Python 3.11 environment with Blender's Python module keeps the optional studio dependencies out of the simulation runtime.

```sh
python3.11 -m venv work/venv-studio
work/venv-studio/bin/python -m pip install 'bpy==4.5.16' 'mujoco==3.17.0' 'numpy==1.26.4' 'Pillow>=10'
work/venv-studio/bin/python tools/render_studio.py robot
work/venv-studio/bin/python tools/render_studio.py gripper
```

Each command writes a 1680 × 988 WebP into `docs/media/`. Pass `--output-dir preview/studio` to inspect a separate render. The script loads MuJoCo's compiled triangle vertices, faces and world poses directly, then uses an orthographic camera, three area lights, AgX color management and a 40-sample Cycles render. The gripper image hides the external stands to expose both jaws. Cylindrical guides represent capsule stems in the studio illustration. Model-input camera frames use MuJoCo's renderer and the sensor-camera calibration.
