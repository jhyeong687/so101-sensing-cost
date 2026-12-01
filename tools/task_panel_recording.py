"""Record researcher panels with video, 100 Hz fields and 4 Hz heat on one clock."""
from base64 import b64encode
from io import BytesIO
import json
import subprocess

import mujoco as mj
import numpy as np
from PIL import Image

from bench_capture import THERMAL_RAMP, THERMAL_SCALE, colorize, write_pcm24
from lab_tasks import THERMAL_ROI, ThermalStrip
from preview_rig import render_view
from sensors import AUDIO_HZ, POINTS_M, visual_options
from thermal_rgb import ThermalRGB


def thermal_snapshot(values, at):
    with BytesIO() as image:
        Image.fromarray(colorize(values,THERMAL_SCALE,THERMAL_RAMP)).save(image,format="PNG")
        source="data:image/png;base64,"+b64encode(image.getvalue()).decode("ascii")
    return {"t":at,"thermal_t_s":at,"thermal":source,
            "thermal_range_C":[float(values.min()),float(values.max())]}


def microphone_summary(audio, series):
    """The reading at t uses the newest complete 10 ms block ending at t."""
    peaks=[float(np.max(abs(block))) for block in np.array_split(audio,600)]
    block_size=AUDIO_HZ//100
    count=len(audio)//block_size
    rms=np.sqrt(np.mean(audio[:count*block_size].reshape(-1,block_size).astype(float)**2,axis=1))
    for row in series:
        sample=round(row["t"]*100)-1
        row["audio_rms_dbfs"]=round(20*np.log10(max(float(rms[sample]),1e-8)),2) if sample>=0 else None
    return peaks


class TaskPanel:
    def __init__(self, resources, bench, folder, view):
        self.bench=bench
        self.folder=folder
        self.thermal_rgb=resources.enter_context(ThermalRGB(bench.model))
        folder.mkdir(exist_ok=True,parents=True)
        self.target,self.eye,self.lens=view
        self.camera=resources.enter_context(mj.Renderer(bench.model,width=640,height=360))
        self.options=visual_options()
        self.rgb=folder/"camera-tmp.mp4"
        command=["ffmpeg","-y","-loglevel","error","-f","rawvideo","-pixel_format","rgb24",
                 "-video_size","640x360","-framerate","50","-i","pipe:0","-an",
                 "-c:v","libx264","-crf","18","-g","25","-pix_fmt","yuv420p",str(self.rgb)]
        self.encoder=resources.enter_context(subprocess.Popen(command,stdin=subprocess.PIPE))
        resources.callback(self.encoder.stdin.close)
        self.rows=[]
        self.dense=[]
        self.thermal=[]
        self.frames=[]
        self.pcm=[]
        self.last_thermal_time=None
        self.start_time=bench.data.time
        rotations=[bench.data.site(side+"_sensor_frame").xmat.reshape(3,3) for side in ("left","right")]
        self.right_to_left=np.rint(rotations[0].T@rotations[1]).astype(int)
        np.testing.assert_array_equal(self.right_to_left,np.diag([-1,1,-1]))

    def sample(self,tick,pads):
        self.dense.append(pads.astype(np.float32))
        self.rows.append([[[int(i)+1,*pad[i].tolist()] for i in np.flatnonzero(np.any(pad!=0,axis=1))]
                          for pad in pads])
        if tick%10==0:
            frame=render_view(self.camera,self.bench.data,self.options,np.array(self.eye),self.target,[0,0,1],self.lens)
            self.encoder.stdin.write(frame.tobytes())

    def step(self):
        bench=self.bench
        self.pcm.append(bench.ring[(bench.steps-1)%len(bench.ring)].copy())
        self.read_thermal()

    def read_thermal(self):
        bench=self.bench
        if bench.thermal_t==self.last_thermal_time:
            return
        self.last_thermal_time=bench.thermal_t
        self.thermal.append(bench.last_thermal.copy())
        at=round(bench.thermal_t-self.start_time,6)
        self.thermal_rgb.capture(bench.data,at)
        frame=thermal_snapshot(bench.last_thermal,at)
        if isinstance(bench.lab,ThermalStrip):
            coverage=float(np.mean(bench.heat.surface_visibility[THERMAL_ROI]))
            frame["cup_roi_visible_fraction"]=coverage
            frame["cup_apparent_C"]=bench.lab.estimate(bench.last_thermal) if coverage>=.75 else None
        self.frames.append(frame)

    def finish(self, series, marks):
        self.encoder.stdin.close()
        if self.encoder.wait():
            raise RuntimeError("Panel camera encoding failed")
        movie=self.folder/"motion.mp4"
        wav=self.folder/"microphone.wav"
        audio=np.concatenate(self.pcm)
        duration=series[-1]["t"]
        assert len(audio)==round(duration*AUDIO_HZ) and len(self.rows)==len(series)
        assert len(self.frames)==1+int(duration*4)
        write_pcm24(wav,audio)
        subprocess.run(["ffmpeg","-y","-loglevel","error","-i",str(self.rgb),"-i",str(wav),
                        "-map","0:v:0","-map","1:a:0","-c:v","copy","-c:a","aac","-b:a","128k",
                        "-movflags","+faststart",str(movie)],check=True)
        self.rgb.unlink()
        source=f"media/materials/{self.folder.name}/"
        document={"duration_s":duration,"sample_rate_Hz":AUDIO_HZ,"tactile_Hz":100,"video_hz":50,
                  "movie":source+"motion.mp4","audio_in_movie":True,"wav":source+"microphone.wav",
                  "raw":source+"sensors.npz","data":source+"panel.json",
                  "series":series,"frames":self.frames,"waveform":microphone_summary(audio,series),
                  "taxel_xyz_mm":(POINTS_M*1000).tolist(),"right_to_left":self.right_to_left.tolist(),
                  "rows":self.rows,"marks":marks}
        np.savez_compressed(self.folder/"sensors.npz",tactile_t_s=[v["t"] for v in series],
                            taxels_xyz_N=self.dense,thermal_t_s=[v["t"] for v in self.frames],
                            thermal_C=self.thermal,audio_Hz=AUDIO_HZ)
        self.thermal_rgb.save(self.folder)
        (self.folder/"panel.json").write_text(json.dumps(document,separators=(",",":"),ensure_ascii=False,allow_nan=False)+"\n")
