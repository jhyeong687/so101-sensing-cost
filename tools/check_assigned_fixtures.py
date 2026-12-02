"""Measure attainable terminal grades with fixed calibration routines on all paired scenes."""
import argparse
import json
from pathlib import Path
import tempfile

from check_fixture_tasks import check as fixture
from check_strip_policies import trial as strip
from check_transport_envelope import run as transport
from run_astra_study import EpisodeKey


def grade(task,entry,folder):
    seed=entry["seed"]
    if task=="warm_transfer":
        return transport(EpisodeKey(seed,entry["visibility"],entry["spacing"]),folder)
    if task=="thermal_window":
        return strip(seed,entry["thermal_profile"],0.,"local_trigger")
    stratum=(entry["spring"]+"_"+entry["position"] if task=="dropper" else entry["visibility"]+"/"+entry["spacing"])
    return fixture(task,stratum,seed,28.)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("runs",type=Path);p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    with a.out.open("x") as out,tempfile.TemporaryDirectory() as tmp:
        for manifest in sorted(a.runs.glob("*/manifest.json")):
            spec=json.loads(manifest.read_text());task=spec["task"]
            seen=set()
            for entry in spec["plan"]:
                seed=entry["seed"]
                if seed in seen:continue
                seen.add(seed)
                try: report=grade(task,entry,Path(tmp))
                except ValueError as exc:report={"success":False,"reason":str(exc)}
                report.update(task=task,seed=seed,controller="fixed_calibration_control",model_calls=0)
                out.write(json.dumps(report,allow_nan=False)+"\n");out.flush()
            print(task,len(seen),flush=True)
