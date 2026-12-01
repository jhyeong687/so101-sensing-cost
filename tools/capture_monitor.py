"""Render synchronized operator cameras and tactile samples directly from each MuJoCo run."""
from contextlib import ExitStack
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import mujoco as mj
import numpy as np
from PIL import Image

from capture_grasp import ROOT, grasp_poses, drive_grasp, PHASES, can_controller, CAN_PHASES
from can_shell import CanShell
from preview_rig import render_view
from bench_capture import bench_targets, drive_fixture, colorize, DEPTH_SCALE, DEPTH_RAMP
from sensors import POINTS_M, CameraRig, read_taxels, visual_options
from thermal_rgb import ThermalRGB

MEDIA = ROOT / "docs/media"
OUT = MEDIA / "monitor"
CAMERAS = ["close", "rgb_left", "rgb_right", "wrist_rgb", "depth"]
FPS = 50
TILE = (480, 360)


def solver_contacts(model, data, forces):
    """Check the reported local sums against the solver in world coordinates."""
    contacts = [[], []]
    world = np.zeros((2, 3))
    wrench = np.zeros(6)
    for i, side in enumerate(("left", "right")):
        skin = model.geom(side + "_skin").id
        frame = data.site(side + "_sensor_frame")
        rotation = frame.xmat.reshape(3, 3)
        for j, contact in enumerate(data.contact):
            if skin in (contact.geom1, contact.geom2):
                mj.mj_contactForce(model, data, j, wrench)
                sign = 1 if skin == contact.geom2 else -1
                force = sign * (contact.frame.reshape(3, 3).T @ wrench[:3])
                world[i] += force
                if np.any(force):
                    position = rotation.T @ (contact.pos-frame.xpos) * 1000
                    reported = (rotation.T @ force) * [1, 1, -1]
                    contacts[i].append([*position.tolist(),*reported.tolist()])
        rotation = data.site(side + "_sensor_frame").xmat.reshape(3, 3)
        world[i] -= rotation @ (forces[i].sum(axis=0) * [1, 1, -1])
    return contacts, float(np.linalg.norm(world, axis=1).max())


def run(trial):
    if trial not in ("deep","check","vial","can"):raise ValueError(trial)
    can = trial=="can"
    vial = trial=="vial"
    deep = trial == "deep"
    archived=trial in ("check","deep")
    if archived:
        trace = json.loads((MEDIA / ("grasp/trace.json" if deep else "trace.json")).read_text())
        native = json.loads((MEDIA / ("grasp/pxsr" if deep else "pxsr-replay") / "index.json").read_text())
    scene={"can":"can_scene.xml","vial":"vial_scene.xml"}.get(trial,"preview_scene.xml")
    model = mj.MjModel.from_xml_path(str(ROOT/"environment"/scene))
    data = mj.MjData(model)
    shell=CanShell(model)
    shell_series=[]
    yield_times=[]
    if can:
        drive=can_controller(model,data)
    elif vial:
        poses=grasp_poses(model,data,.026,.032)
    else:
        poses=grasp_poses(model,data) if deep else bench_targets(model,data)
    rows, full, contacts = [], [], []
    duration = 15. if can else 5.5 if vial else trace["duration_s"]
    heights=[]
    dt = model.opt.timestep
    assert abs(dt - .002) < 1e-12
    max_residual = 0.
    def relative_axes():
        left,right=(data.site(s+"_sensor_frame").xmat.reshape(3,3) for s in ("left","right"))
        return left.T @ right
    pad_axes = np.rint(relative_axes())
    np.testing.assert_array_equal(pad_axes,np.diag([-1,1,-1]))
    max_rotation_error = 0.
    movie = OUT / (trial + ".mp4")
    with ExitStack() as stack:
        rig = CameraRig(model)
        stack.callback(rig.close)
        close = stack.enter_context(mj.Renderer(model, height=480, width=640))
        options = visual_options()
        size = f"{TILE[0]*3}x{TILE[1]*2}"
        cmd = ["ffmpeg","-y","-loglevel","error","-f","rawvideo","-pix_fmt","rgb24","-s",size,
               "-r",str(FPS),"-i","pipe:0","-an","-c:v","libx264","-preset","fast","-crf","17",
               "-g",str(FPS//2),"-pix_fmt","yuv420p","-movflags","+faststart",str(movie)]
        encoder = stack.enter_context(subprocess.Popen(cmd, stdin=subprocess.PIPE))
        stack.callback(encoder.stdin.close)
        for step in range(round(duration/dt)+1):
            if step:
                t = (step-1)/500
                if can:
                    drive(t)
                elif deep or vial:
                    drive_grasp(model, data, t, poses,19. if vial else 22.)
                else:
                    drive_fixture(model, data, t, *poses)
                mj.mj_step(model, data)
            mj.mj_forward(model, data)
            if can and step:
                events=shell.update(data)
                if events:yield_times.append(step/500)
            if step % 5:
                continue
            max_rotation_error = max(max_rotation_error, float(np.max(np.abs(relative_axes()-pad_axes))))
            f = read_taxels(model, data)
            contact, residual = solver_contacts(model, data, f)
            contacts.append(contact)
            if can:
                mechanics=shell.telemetry(data)
                shell_series.append([mechanics[key][0] for key in ("indent_mm","residual_mm","temperature_rise_mK")])
            max_residual = max(max_residual, residual)
            full.append(f)
            # Preserve raw N to double precision; only exact zero vectors are implicit.
            rows.append([[[int(i)+1, *pad[i].tolist()] for i in np.flatnonzero(np.any(pad != 0, axis=1))]
                         for pad in f])
            heights.append(float(data.body("canister_1").xpos[2]))
            if step % (500//FPS):
                continue
            z = data.body("canister_1").xpos[2]
            focus = (np.array([.190,.046,.040+.70*max(0,z-.01937)]) if can or vial else
                     np.array([.190,.046,.030+.55*max(0,z-.0144)]))
            view = render_view(close,data,options,focus+[.25,.14,.072],focus,[0,0,1],.192)
            rgb, depth = rig.read(data)
            images = [view, *(Image.fromarray(rgb[name]) for name in CAMERAS[1:4]),
                      Image.fromarray(colorize(depth,DEPTH_SCALE,DEPTH_RAMP))]
            atlas = Image.new("RGB",(3*TILE[0],2*TILE[1]),"#101413")
            for i,img in enumerate(images):
                img.thumbnail(TILE,Image.Resampling.LANCZOS)
                atlas.paste(img, ((i%3)*TILE[0]+(TILE[0]-img.width)//2,
                                  (i//3)*TILE[1]+(TILE[1]-img.height)//2))
            encoder.stdin.write(atlas.tobytes())
    assert encoder.returncode == 0 and max_residual < 1e-9 and max_rotation_error < 1e-10
    full = np.array(full)
    assert np.isfinite(full).all() and full[...,2].min() >= -1e-12
    if trial=="check":
        with np.load(MEDIA/"bench-raw.npz") as old:
            np.testing.assert_allclose(full[1:],old["taxels_xyz_N"],atol=2e-7,rtol=0)
    if deep:
        previous=json.loads((MEDIA/"grasp/force.json").read_text())
        np.testing.assert_allclose(full[1:,:,:,2].sum(axis=2),[x["normal_N"] for x in previous],atol=5.1e-6,rtol=0)
    for frame, receipt in (zip(trace["frames"],native["frames"],strict=True) if archived else []):
        recorded = full[round(frame["t"]*100)]
        np.testing.assert_allclose(recorded,frame["taxels_xyz_N"],atol=2e-7,rtol=0)
        np.testing.assert_array_equal(np.rint(recorded*10)/10, receipt["forces_N"])
        np.testing.assert_array_equal(np.rint(recorded.sum(axis=1)*10)/10,receipt["totals_N"])
    audit = dict(samples=len(full), video_frames=round(duration*FPS)+1,
                 max_world_force_residual_N=max_residual, max_relative_axis_error=max_rotation_error, verified_native_instants=len(native["frames"]) if archived else 0)
    if vial:
        middle=(POINTS_M[:,1]>=.009)&(POINTS_M[:,1]<.020)
        central=full[:,:,middle,2].sum(axis=2)
        audit.update(middle_band_y_mm=[9,20],hold_s=[2.85,3.2],
                     minimum_middle_Fz_N=central[285:321].min(axis=0).tolist(),
                     at_3s_middle_Fz_N=central[300].tolist(),at_3s_total_Fz_N=full[300,:,:,2].sum(axis=1).tolist(),
                     lift_at_3s_mm=1000*(heights[300]-heights[25]))
        assert min(audit["minimum_middle_Fz_N"])>1. and audit["lift_at_3s_mm"]>30 and not full[-1].any()
    payload = dict(taxel_xyz_mm=(POINTS_M*1000).tolist(),source="MuJoCo contact solver; force on each pad", tactile_hz=100, video_hz=FPS,
                   start_s=0, right_to_left=pad_axes.astype(int).tolist(), duration_s=duration, cameras=CAMERAS, rows=rows, solver_contacts=contacts, audit=audit)
    if can:
        payload["phases"]=CAN_PHASES
        payload["shell"]={"columns":["indent_mm","residual_mm","temperature_rise_mK"],"rows":shell_series,"yield_s":yield_times}
        mid=(POINTS_M[:,1]>=.009)&(POINTS_M[:,1]<.020)
        audit.update(lift_at_5_5s_mm=1000*(heights[550]-heights[25]),
                     at_5_5s_middle_Fz_N=full[550,:,mid,2].sum(axis=0).tolist(),
                     at_5_5s_total_Fz_N=full[550,:,:,2].sum(axis=1).tolist(),
                     peak_indent_mm=max(v[0] for v in shell_series),final_residual_mm=shell_series[-1][1],
                     yield_s=yield_times)
        assert audit["lift_at_5_5s_mm"]>20 and min(audit["at_5_5s_middle_Fz_N"])>.1
        assert all(9<t<12 for t in yield_times) and yield_times and shell_series[-1][1]>.5 and not full[-1].any()
    (OUT/(trial+".json")).write_text(json.dumps(payload,separators=(",",":"),allow_nan=False)+"\n")
    print(trial,audit,flush=True)


def capture_multimodal(trial, output=None, on_thermal=None):
    from bench_capture import run as capture_sensors
    def controller(model, data):
        poses=grasp_poses(model,data,.026,.032)
        return lambda t: drive_grasp(model,data,t,poses,19.)
    can=trial=="can"
    phases=CAN_PHASES if can else PHASES
    capture_sensors(output or OUT/(trial+"-sensors"),ROOT/"environment"/(trial+"_scene.xml"),
                    controller=can_controller if can else controller, duration=phases[-1][0],
                    phase=lambda t: next(name for end,name in phases if t<=end),
                    prefix="media/monitor/"+trial+"-sensors",save_images=not can,on_thermal=on_thermal)


def capture_can_thermal_rgb():
    folder = OUT / "can-sensors"
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as resources:
        output = Path(tmp)
        rgb = None

        def record(model, data, at):
            nonlocal rgb
            if rgb is None:
                rgb = resources.enter_context(ThermalRGB(model))
            rgb.capture(data, at)

        capture_multimodal("can", output, record)
        with np.load(output/"bench-raw.npz") as new, np.load(folder/"bench-raw.npz") as old:
            for key in ("thermal_C", "frame_t_s", "thermal_subpage_t_s"):
                np.testing.assert_array_equal(new[key], old[key])
        rgb.save(folder)


def mux_can_audio():
    """Bind the PNG/NPZ run's 48 kHz mic to the atlas on the identical simulation clock."""
    source=OUT/"can.mp4"
    wav=OUT/"can-sensors/bench.wav"
    result=OUT/"can-with-audio.tmp.mp4"
    try:
        subprocess.run(["ffmpeg","-y","-loglevel","error","-i",str(source),"-i",str(wav),
                        "-map","0:v:0","-map","1:a:0","-c:v","copy","-c:a","aac","-b:a","128k",
                        "-movflags","+faststart",str(result)],check=True)
        result.replace(source)
    finally:
        result.unlink(missing_ok=True)


if __name__ == "__main__":
    OUT.mkdir(parents=True,exist_ok=True)
    for trial_name in sys.argv[1:] or ["deep","check","vial"]:
        if trial_name=="can-audio":
            mux_can_audio()
        elif trial_name=="can-thermal-rgb":
            capture_can_thermal_rgb()
        elif trial_name in ("vial-sensors","can-sensors"):
            capture_multimodal(trial_name.split("-")[0])
        else:
            run(trial_name)
