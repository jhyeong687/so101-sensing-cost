"""Index the existing long can trial for the materials viewer without recapturing it."""
import json
import sys
import wave

import numpy as np

from preview_rig import ROOT

sys.path.insert(0,str(ROOT/"environment"))
from task_panel_recording import microphone_summary, thermal_snapshot


def main():
    media=ROOT/"docs/media"
    monitor=media/"monitor"
    raw=json.loads((monitor/"can.json").read_text())
    series=[]
    for i,(pads,mechanics) in enumerate(zip(raw["rows"],raw["shell"]["rows"],strict=True)):
        indent,residual,rise=mechanics
        series.append({"t":i/raw["tactile_hz"],"pad_N":[sum(p[3] for p in pad) for pad in pads],
                       "dent_mm":indent,"residual_mm":residual,"plastic_rise_mK":rise})
    with np.load(monitor/"can-sensors/bench-raw.npz") as samples:
        frames=[thermal_snapshot(frame,float(t)) for t,frame in zip(samples["frame_t_s"],samples["thermal_C"],strict=True)]
    with wave.open(str(monitor/"can-sensors/bench.wav")) as pcm:
        assert pcm.getsampwidth()==3 and pcm.getnchannels()==1
        sample_rate=pcm.getframerate()
        bytes_24=np.frombuffer(pcm.readframes(pcm.getnframes()),dtype=np.uint8).reshape(-1,3).astype(np.int32)
    audio=((bytes_24[:,0] | (bytes_24[:,1]<<8) | (bytes_24[:,2]<<16))^0x800000)-0x800000
    payload={"duration_s":raw["duration_s"],"sample_rate_Hz":sample_rate,"tactile_Hz":raw["tactile_hz"],
             "video_hz":raw["video_hz"],"camera_atlas":True,"audio_in_movie":True,
             "movie":"media/monitor/can.mp4","field_file":"media/monitor/can.json",
             "wav":"media/monitor/can-sensors/bench.wav","raw":"media/monitor/can-sensors/bench-raw.npz",
             "data":"media/monitor/can.json","series":series,"frames":frames,
             "waveform":microphone_summary(audio/2**23,series),"marks":{"yield":raw["shell"]["yield_s"][0]}}
    (media/"materials/can-long.json").write_text(json.dumps(payload,separators=(",",":"),allow_nan=False)+"\n")


if __name__=="__main__":
    main()
