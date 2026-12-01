"""Researcher-visible measurements captured on one MuJoCo state at a decision boundary."""
import base64
import fcntl
from io import BytesIO
import json
import os
from pathlib import Path
import tempfile

import numpy as np
from PIL import Image
from bench_capture import colorize, DEPTH_RAMP, THERMAL_SCALE, THERMAL_RAMP
from sensors import read_taxels

FEED=Path(__file__).resolve().parents[1]/"local/vendor-software/sim-feed"


def atomic_json(path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w",dir=path.parent,delete=False) as output:
        tmp=Path(output.name)
        try:
            json.dump(value,output,allow_nan=False,separators=(",",":"))
            output.close()
            os.replace(tmp,path)
        finally:
            tmp.unlink(missing_ok=True)


def publish_pad(mode, sequence, t, forces, episode):
    atomic_json(FEED/"selected.json",{"source":"simulation","mode":mode,"sequence":sequence,
                "t":t,"taxels_xyz_N":forces,"episode":episode})


def acquire_writer():
    FEED.mkdir(parents=True,exist_ok=True)
    lock=(FEED/"writer.lock").open("a")
    try:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        raise ValueError("현재 실험에서 가상 PaXini 포트를 사용 중입니다.")
    return lock


def image_url(values, fmt="JPEG"):
    encoded = BytesIO()
    Image.fromarray(values).save(encoded, format=fmt, quality=85)
    return "data:image/" + fmt.lower() + ";base64," + base64.b64encode(encoded.getvalue()).decode("ascii")


def capture(bench, sample, sequence, terminal, feedback):
    robot = bench.robot_state()
    rgb, depth = bench.camera.read(bench.data)
    forces = read_taxels(bench.model, bench.data)
    at = bench.steps % len(bench.ring)
    audio = np.concatenate((bench.ring[at:], bench.ring[:at])).ravel()
    heat = bench.last_thermal
    operator = {"sample": sample, "thermal_t_s": float(bench.thermal_t),
                "depth_scale_m": [.195, 2.], "depth_valid_pct": round(float(np.isfinite(depth).mean()*100.), 2),
                "thermal_image": image_url(colorize(heat, THERMAL_SCALE, THERMAL_RAMP), "PNG"),
                "thermal_range_C": [float(np.min(heat)), float(np.max(heat))],
                "audio_rms_dbfs": round(float(20 * np.log10(max(float(np.sqrt(np.mean(audio**2))), 1e-8))), 3),
                "waveform": [round(float(np.max(abs(block))), 5) for block in np.array_split(audio, 64)],
                "shell": bench.shell.telemetry(bench.data) if sample == "can" else None}
    frame = {"source": "mujoco-local", "sequence": sequence, "terminal": terminal,
                 "robot": robot, "t": robot["sim_t_s"], "feedback": feedback, "operator": operator,
                 "sensors": {cam: image_url(im) for cam, im in rgb.items()},
                 "taxels_xyz_N": forces.tolist(), "taxels_N": forces[:, :, 2].tolist(),
                 "normal_N": forces[:, :, 2].sum(axis=1).tolist()}
    frame["sensors"]["depth"] = image_url(colorize(depth, [.195, 2.], DEPTH_RAMP, invalid=(0, 0, 0)), "PNG")
    if bench.operator_samples:
        totals = []
        with (bench.folder/"operator-tactile.jsonl").open("a") as archive:
            for t, field in bench.operator_samples:
                pads = [[[int(i)+1, *pad[i].tolist()] for i in np.flatnonzero(np.any(pad != 0, axis=1))]
                        for pad in field]
                archive.write(json.dumps({"t":t,"pads":pads},separators=(",",":"),allow_nan=False)+"\n")
                totals.append({"t":t,"xyz_N":field.sum(axis=1).tolist()})
        frame["tactile_segment"] = totals
        bench.operator_samples.clear()
    frame["episode"] = bench.folder.name
    frame["thermal_t_s"]=operator["thermal_t_s"]
    frame["audio_interval_s"]=[round(frame["t"]-.25,5),frame["t"]]
    return frame


def log_alignment(bench,frame):
    keys=("episode","sequence","t","taxels_xyz_N","normal_N","robot","thermal_t_s","audio_interval_s")
    with (bench.folder/"operator-alignment.jsonl").open("a") as stream:
        stream.write(json.dumps({k:frame[k] for k in keys},separators=(",",":"),allow_nan=False)+"\n")
