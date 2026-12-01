"""Replay the three material trajectories and match every tactile sample before publishing video."""
import json
from pathlib import Path
import subprocess
import tempfile

import mujoco as mj
import numpy as np
from capture_materials import ROOT, Bench, EpisodeKey, perform_grip, render_view, read_taxels, visual_options
from sensors import POINTS_M
from thermal_rgb import ThermalRGB


def run(trial,tmp):
    folder=ROOT/"docs/media/materials"/trial["id"]
    with np.load(folder/"sensors.npz") as npz:
        fields=npz["taxels_xyz_N"]
        ts=npz["tactile_t_s"]
        thermal_times=npz["thermal_t_s"]
        temperatures=npz["thermal_C"]
    bench=Bench(EpisodeKey(trial["seed"],"thermal_only","open",trial["sample"]),tmp)
    data=bench.data
    start=bench.steps
    xy=data.geom(f"wall_{bench.mission.warm_index}").xpos[:2].copy()
    rotations=[data.site(side+"_sensor_frame").xmat.reshape(3,3) for side in ("left","right")]
    relative=np.rint(rotations[0].T @ rotations[1]).astype(int)
    np.testing.assert_array_equal(relative,np.diag([-1,1,-1]))
    options=visual_options()
    rows=[]
    cmd=["ffmpeg","-y","-loglevel","error","-f","rawvideo","-pix_fmt","rgb24","-s","640x360",
         "-r","50","-i","pipe:0","-an","-c:v","libx264","-crf","18","-g","25","-pix_fmt",
         "yuv420p","-movflags","+faststart",str(folder/"motion.mp4")]
    try:
        with (ThermalRGB(bench.model) as aligned, mj.Renderer(bench.model,width=640,height=360) as camera,
              subprocess.Popen(cmd,stdin=subprocess.PIPE) as encoder):
            def sample():
                tick=bench.steps-start
                if tick%5:return
                i=len(rows)
                f=read_taxels(bench.model,data)
                assert abs(ts[i]-tick/bench.hz)<1e-8
                np.testing.assert_allclose(f,fields[i],atol=3e-7,rtol=1e-7)
                rows.append([[[int(k)+1,*pad[k].tolist()] for k in np.flatnonzero(np.any(pad!=0,axis=1))] for pad in f])
                if tick%125==0:
                    j=len(aligned.times)
                    at=round(bench.thermal_t-start/bench.hz,4)
                    np.testing.assert_allclose(at,thermal_times[j],atol=1e-8)
                    np.testing.assert_array_equal(bench.last_thermal,temperatures[j])
                    aligned.capture(data,at)
                if tick%10==0:
                    im=render_view(camera,data,options,np.array([.51,-.315,.213]),[.205,.022,.041],[0,0,1],.235)
                    encoder.stdin.write(im.tobytes())
            advance=bench.advance
            def record(steps):
                for _ in range(steps):
                    advance(1)
                    sample()
            bench.advance=record
            sample()
            perform_grip(bench,xy,trial["requested_gap_mm"],start)
            encoder.stdin.close()
            if encoder.wait():raise RuntimeError("Camera encoding failed")
            assert len(aligned.times)==len(thermal_times)
            aligned.save(folder)
    finally:
        bench.camera.close()
    assert len(rows)==len(fields) and not np.any(fields[-1])
    stream=dict(tactile_hz=100,video_hz=50,taxel_xyz_mm=(POINTS_M*1000).tolist(),right_to_left=relative.tolist(),rows=rows)
    (folder/"field.json").write_text(json.dumps(stream,separators=(",",":"),allow_nan=False)+"\n")
    print(trial["id"],len(rows),"verified force samples",flush=True)


if __name__=="__main__":
    trials=json.loads((ROOT/"docs/media/materials/index.json").read_text())["trials"]
    with tempfile.TemporaryDirectory() as tmp:
        for trial in trials:run(trial,Path(tmp))
