"""Paired apparent-size/range ambiguity on a spring-loaded target in MuJoCo."""
import argparse
import hashlib
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import mujoco as mj
import numpy as np
from PIL import Image

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
sys.path.insert(0, str(ROOT / "environment"))
from sensors import CameraRig, CALIBRATION
from bench_capture import colorize, DEPTH_RAMP

CAMERA_SOURCE = ROOT / "environment/so101.xml"
LEVELS = np.array([.285, .405])
DEPTH_LIMITS = (CALIBRATION["depth_min_m"], CALIBRATION["depth_max_m"])
HOLD_DOWN_M = .006
TIP_START_M = .016
SPLITS = {"development": range(2026166100, 2026166103), "evaluation": range(2026166200, 2026166208)}


def cameras():
    """Express the original pair in the wrist RGB coordinate frame."""
    wrist = ET.parse(CAMERA_SOURCE)
    rgb, depth = (wrist.find(f".//camera[@name='{n}']") for n in ("wrist_rgb", "wrist_depth"))
    axes = np.fromstring(rgb.get("xyaxes"), sep=" ").reshape(2, 3)
    basis = np.column_stack([*axes, np.cross(*axes)])
    assert np.allclose(basis.T @ basis, np.eye(3)) and rgb.get("xyaxes") == depth.get("xyaxes")
    source_origin = np.fromstring(rgb.get("pos"), sep=" ")
    entries = []
    for camera in (rgb, depth):
        relative = basis.T @ (np.fromstring(camera.get("pos"), sep=" ") - source_origin)
        camera.set("pos", " ".join(map(str, relative)))
        camera.set("xyaxes", "1 0 0 0 1 0")
        entries.append(ET.tostring(camera, encoding="unicode"))
    return "".join(entries)


def scene_params(seed, level):
    rng = np.random.default_rng(seed)
    u, v = rng.uniform(-8, 8, 2)
    wx, wy = rng.uniform(48, 72, 2)
    shade = rng.uniform(.52, .78)
    d = LEVELS[level] + rng.uniform(-.0009, .0009, 2)[level]
    return dict(distance=d, x=u*d/462.1386899, y=v*d/462.8692321,
                half_x=wx*d/462.1386899, half_y=wy*d/462.8692321, green=shade)


def fixture(p):
    d = p["distance"]
    xml = f'''<mujoco model="axial press">
    <option timestep=".001" gravity="0 0 0" integrator="implicitfast"/>
    <statistic extent="1" center="0 0 -.4"/>
    <visual><global offwidth="848" offheight="480"/><map znear=".002" zfar="3"/>
        <quality offsamples="0"/><headlight ambient="1 1 1" diffuse="0 0 0" specular="0 0 0"/></visual>
    <worldbody>{cameras()}
      <camera name="rgb_scene_left"/><camera name="rgb_scene_right"/>
      <camera name="operator" pos="0 -.46 -.19" xyaxes="1 0 0 0 .29 .957" fovy="36"/>
      <geom name="back" type="box" pos="0 0 -1.02" size="3 3 .02" rgba=".08 .09 .10 1" contype="0" conaffinity="0"/>
      <body name="target" pos="{p['x']} {p['y']} {-d-.003}">
       <joint name="stroke" type="slide" axis="0 0 -1" stiffness="175" damping="1.5" limited="true" range="0 .014"/>
       <geom name="face" type="box" size="{p['half_x']} {p['half_y']} .003" mass=".035" rgba=".17 {p['green']} .45 1"/>
      </body>
      <body name="tool" pos="0 0 .02">
       <joint name="travel" type="slide" axis="0 0 -1" damping="4"/>
       <geom name="tip" type="sphere" size=".004" mass=".045" rgba=".85 .80 .50 1"/>
      </body>
    </worldbody><actuator><position name="linear" joint="travel" kp="3000" forcelimited="true" forcerange="-8 8"/></actuator>
    </mujoco>'''
    model = mj.MjModel.from_xml_string(xml)
    data = mj.MjData(model)
    mj.mj_forward(model, data)
    return model, data


def projection(model, data, name):
    cam = model.camera(name).id
    fx, fy = model.cam_intrinsic[cam,:2] * model.cam_resolution[cam] / model.cam_sensorsize[cam]
    return data.cam_xpos[cam].copy(), data.cam_xmat[cam].reshape(3, 3).copy(), fx, fy


def register(model, data, native):
    """Z-buffer one native depth image in RGB coordinates, with pixel-center convention."""
    xyz, rot, fx, fy = projection(model, data, "wrist_depth")
    org, rr, rx, ry = projection(model, data, "wrist_rgb")
    y, x = np.nonzero(np.isfinite(native))
    z = native[y,x]
    h, w = native.shape
    local = np.column_stack(((x+.5-w/2)*z/fx, (h/2-y-.5)*z/fy, -z))
    rgb_xyz = ((local @ rot.T + xyz) - org) @ rr
    dist = -rgb_xyz[:,2]
    u = np.floor(320 + rx*rgb_xyz[:,0]/dist).astype(int)
    v = np.floor(180 - ry*rgb_xyz[:,1]/dist).astype(int)
    good = (u >= 0) & (u < 640) & (v >= 0) & (v < 360) & (dist>0)
    aligned = np.full(360*640, np.inf, dtype=np.float32)
    np.minimum.at(aligned, v[good]*640+u[good], dist[good])
    aligned[~np.isfinite(aligned)] = np.nan
    return aligned.reshape(360,640)


def decode_depth_png(image):
    """Recover the midpoint of the meter interval represented by each palette entry."""
    lut = np.linspace(*DEPTH_LIMITS, 32769)
    colors = colorize(lut, DEPTH_LIMITS, DEPTH_RAMP)
    # Pack 24-bit colours so we need only decode colours present in this image.
    packed = image.astype(np.uint32) @ np.array([65536, 256, 1], dtype=np.uint32)
    keys, inverse = np.unique(packed, return_inverse=True)
    decoded = []
    for k in keys:
        if k == 0:
            decoded.append(np.nan)
            continue
        rgb = np.array([int(k) >> 16, (int(k) >> 8) & 255, int(k) & 255])
        error = np.square(colors.astype(float)-rgb).sum(axis=1)
        decoded.append(float(np.median(lut[error==error.min()])))
    return np.array(decoded, dtype=np.float32)[inverse].reshape(packed.shape)


def capture(seed, level, folder):
    p = scene_params(seed, level)
    model, data = fixture(p)
    rig = CameraRig(model)
    try:
        images, native = rig.read(data)
        rgb = images["wrist_rgb"]
        aligned = register(model, data, native)
        encoded = colorize(native, DEPTH_LIMITS, DEPTH_RAMP, invalid=(0,0,0))
        palette_registered = register(model, data, decode_depth_png(encoded))
        org, rot, fx, fy = projection(model, data, "wrist_depth")
        errors = []
        hit = {}
        for x in range(220, 620, 25):
            for y in range(160, 330, 20):
                direction = np.array([(x+.5-424)/fx, (240-y-.5)/fy,-1.])
                norm = np.linalg.norm(direction)
                gid = np.empty(1, dtype=np.int32)
                ray = mj.mj_ray(model,data,org,rot @ (direction/norm),rig.options.geomgroup,True,-1,gid)
                if gid[0] in (model.geom("face").id, model.geom("back").id):
                    errors.append(abs(native[y,x] - ray/norm))
                    name = model.geom(gid[0]).name
                    hit[name] = hit.get(name,0)+1
    finally:
        rig.close()
    assert hit.get("face",0)>4 and hit.get("back",0)>4
    path = folder / f"{seed}-{'near' if level==0 else 'far'}"
    Image.fromarray(rgb).save(path.with_suffix(".png"))
    Image.fromarray(encoded).save(path.with_name(path.name+"-depth-packet.png"))
    np.savez_compressed(path.with_suffix(".npz"), native_axial_m=native, rgb_registered_axial_m=aligned)
    return {"seed":seed,"level":level,"true_distance_m":p["distance"],
            "minmax_ray_counts":hit,"ray_max_abs_error_mm":float(np.max(errors)*1000),
            "ray_median_abs_error_mm":float(np.median(errors)*1000),
            "rgb_sha256":hashlib.sha256(rgb.tobytes()).hexdigest(),
            "files":str(path.relative_to(OUT))}, rgb, aligned, palette_registered


def rgb_features(rgb):
    green = (rgb[:,:,1].astype(int) - rgb[:,:,0]) > 30
    y,x = np.nonzero(green)
    assert len(x)>1800
    return np.array([x.min(),x.max(),y.min(),y.max(),np.median(rgb[y,x,1])], dtype=float)


def range_from_packet(rgb, registered):
    bounds = rgb_features(rgb)
    cx = int((bounds[0]+bounds[1])/2)
    cy = int((bounds[2]+bounds[3])/2)
    roi = registered[cy-8:cy+9,cx-8:cx+9]
    values = roi[np.isfinite(roi)]
    assert len(values) > 150
    return float(np.median(values))


def run_motion(seed, level, selected_distance, observer=None, initial_solver=False):
    model, data = fixture(scene_params(seed,level))
    if not initial_solver:
        # Preserve the original 6-mm shape. Faster contact dynamics keep the
        # 4-mm tip from passing through it under a grossly excessive command.
        for name in ("tip","face"):
            geom = model.geom(name).id
            model.geom_solref[geom] = [.003, 1]
            model.geom_solimp[geom,:3] = [.98, .998, .0005]
        model.jnt_solref[model.joint("stroke").id] = [.004, 1]
    ids = {model.geom("tip").id,model.geom("face").id}
    max_stroke = max_force = 0.
    touch_time = None
    last = 0.
    wrench = np.zeros(6)
    target = TIP_START_M + selected_distance + HOLD_DOWN_M
    for i in range(1350):
        f = min((i+1)/1050,1.)
        data.ctrl[0] = target*f*f*(3-2*f)
        mj.mj_step(model,data)
        stroke = float(data.joint("stroke").qpos[0])
        max_stroke = max(max_stroke,stroke)
        last = stroke
        current_force = 0.
        for j,c in enumerate(data.contact):
            if {c.geom1,c.geom2}==ids:
                mj.mj_contactForce(model,data,j,wrench)
                if wrench[0] > .005 and touch_time is None:
                    touch_time = float(data.time)
                current_force += float(wrench[0])
                max_force = max(max_force,float(wrench[0]))
        if observer is not None and (i == 0 or (i+1)%10 == 0):
            observer(model,data,stroke,max_stroke,current_force)
    outcome = ("miss" if touch_time is None else "overstroke" if max_stroke>.009
               else "short" if last<.003 else "success")
    return dict(outcome=outcome,first_contact_s=touch_time,peak_stroke_mm=max_stroke*1000,
                final_stroke_mm=last*1000,peak_contact_N=max_force,selected_depth_m=float(selected_distance))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--split",choices=["development","evaluation"],required=True)
    parser.add_argument("--initial-solver", action="store_true", help="Reproduce the archived default-softness pass")
    args=parser.parse_args()
    split=args.split
    ledger_dir=OUT/"initial-solver" if args.initial_solver else OUT
    folder=OUT/"raw"/split
    folder.mkdir(parents=True,exist_ok=True)
    dev_path = ledger_dir/"development.json"
    if split=="evaluation":
        dev=json.loads(dev_path.read_text())["scenes"]
        features=np.array([s["rgb_features"] for s in dev])
        labels=np.array([s["level"] for s in dev])
    scenes=[]
    rows=[]
    for seed in SPLITS[split]:
        pair=[capture(seed,j,folder) for j in range(2)]
        difference=np.abs(pair[0][1].astype(int)-pair[1][1].astype(int))
        for j,(s,rgb,own,palette_depth) in enumerate(pair):
            feats=rgb_features(rgb)
            estimates={"native":range_from_packet(rgb,own), "registered_palette":range_from_packet(rgb,palette_depth),
                       "paired_swap":range_from_packet(rgb,pair[1-j][2])}
            if split=="evaluation":
                # Both depth strata occur at every dev silhouette. Fixed
                # nearest-neighbor tie break in authored order prefers near.
                estimates["rgb_only"]=LEVELS[labels[np.argmin(np.linalg.norm(features-feats,axis=1))]]
            s.update(rgb_features=feats.tolist(),paired_rgb_differing_pixels=int(np.any(difference,axis=2).sum()),
                     paired_rgb_max_8bit=int(difference.max()))
            scenes.append(s)
            for policy,estimate in estimates.items():
                chosen=LEVELS[np.argmin(abs(LEVELS-estimate))]
                rows.append(dict(seed=seed,level=j,policy=policy,observed_estimate_m=float(estimate),
                                 **run_motion(seed,j,chosen,initial_solver=args.initial_solver)))
    summary={p:{o:sum(x["outcome"]==o for x in rows if x["policy"]==p) for o in ["success","short","miss","overstroke"]}
             for p in sorted({x["policy"] for x in rows})}
    (ledger_dir/f"{split}.json").write_text(json.dumps(dict(split=split,mujoco=mj.__version__,scenes=scenes,
                                                      trials=rows,counts=summary),indent=2,allow_nan=False)+"\n")
    print(split,summary,flush=True)
    print("ambiguous RGB paired pixel diffs",[(s["seed"],s["paired_rgb_differing_pixels"]) for s in scenes[::2]])


if __name__=="__main__":
    main()
