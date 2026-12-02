"""Check counterfactual co-registration of both policy interfaces before any decision."""
import argparse
import csv
import hashlib
import json
import tempfile
from pathlib import Path
import numpy as np
from PIL import Image
from run_astra_study import Bench, EpisodeKey, DropperKey, ThermalKey, Skillbook
from pilot_console import CHANNELS


def fingerprint(task, entry, arm, folder):
    args={k:v for k,v in entry.items() if k!="condition"}
    key=(ThermalKey(**args) if task=="thermal_window" else DropperKey(**args) if task=="dropper" else EpisodeKey(**args))
    lab=getattr(key,"task",None)
    bench=Bench(key,folder,task=lab,thermal_profile=getattr(key,"fixture_profile",getattr(key,"thermal_profile","warming")))
    try:
        greet=Skillbook(bench,arm,lab,"event",task=="thermal_window").greeting()
        assert bool(greet.get("initial"))==(arm=="A")
        raw=greet["initial"]["sensors"] if arm=="A" else bench.packet(list(CHANNELS))
        physical=hashlib.sha256()
        for value in (bench.data.qpos,bench.data.qvel,bench.data.ctrl,bench.data.xpos,bench.model.geom_rgba,
                      bench.last_thermal,bench.ring):
            physical.update(np.ascontiguousarray(value).tobytes())
        hashes={}; pixels={}; metadata={}
        for ch,sample in sorted(raw.items()):
            value=dict(sample)
            if "image" in value:
                with Image.open(value.pop("image")) as im:
                    pixels[ch]=np.asarray(im).copy()
                    metadata[ch]=value.copy()
                    value["pixel_sha256"]=hashlib.sha256(im.tobytes()).hexdigest()
            hashes[ch]=hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()
        return np.round(bench.data.time,8),physical.hexdigest(),hashes,pixels,metadata
    finally:
        bench.camera.close()


def audit(root,out):
    with tempfile.TemporaryDirectory() as tmp, out.open("x",newline="") as sink:
        writer=None
        for manifest in sorted(root.glob("*/manifest.json")):
            spec=json.loads(manifest.read_text())
            task=spec["task"]
            seen=set()
            for entry in spec["plan"]:
                seed=entry["seed"]
                if seed in seen:continue
                seen.add(seed)
                a=fingerprint(task,entry,"A",Path(tmp))
                c=fingerprint(task,entry,"C",Path(tmp))
                assert a[:2]==c[:2] and a[4]==c[4], (task,seed,"physics or calibration differs")
                for ch in ("thermal","audio","touch_left","touch_right","depth"):
                    assert a[2][ch]==c[2][ch], (task,seed,ch)
                assert len(a[2])==8
                row=dict(task=task,seed=seed,sim_s=a[0],physical_sha256=a[1],**a[2])
                for ch in ("rgb_left","rgb_right","wrist_rgb"):
                    delta=np.abs(a[3][ch].astype(np.int16)-c[3][ch].astype(np.int16))
                    row[ch+"_C_sha256"]=c[2][ch]
                    row[ch+"_max_code_delta"]=int(delta.max())
                    row[ch+"_differing_pixels"]=int(np.any(delta,axis=-1).sum())
                if writer is None:
                    writer=csv.DictWriter(sink,fieldnames=list(row));writer.writeheader()
                writer.writerow(row);sink.flush()
            print(task,len(seen),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path);p.add_argument("--out",required=True,type=Path)
    args=p.parse_args();audit(args.root,args.out)
