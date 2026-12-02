"""Publish the actual attached images and tactile observations for the eight pilot films."""
import base64
import hashlib
import json
import re
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "experiments/2026-12-02/data"
OUTPUT = ROOT / "docs/media/astra-inputs"

def export(archive, case):
    images = {}
    calls = []
    turns = archive.read(f"{case}/turns.jsonl").splitlines()
    for line in turns:
        turn = json.loads(line)
        raw = archive.read(f"{case}/prompt-{turn['index']:03d}.json")
        prompt = json.loads(raw)
        wire = json.dumps(prompt, ensure_ascii=False, separators=(",", ":")).encode()
        assert hashlib.sha256(wire).hexdigest() == turn["prompt_sha256"]
        observations = [entry["observation"] for entry in prompt["earlier_public_turns"] if "observation" in entry]
        observations.append(prompt["latest_observation"])
        attachments = []
        for path, digest in zip(turn["image_files"],turn["image_sha256"],strict=True):
            payload = archive.read(f"{case}/{path}")
            assert hashlib.sha256(payload).hexdigest() == digest
            channel = re.fullmatch(r"\d+-(.+)\.png", Path(path).name).group(1)
            attachments.append([channel,digest])
            if digest not in images:
                images[digest] = base64.b64encode(payload).decode("ascii")
        pads = {}
        for observation in observations:
            for side in ("touch_left","touch_right"):
                sensor = observation.get("sensors", {}).get(side, {})
                if "nonzero_index_Fx_Fy_Fz_N" in sensor:
                    pads.setdefault(side,{})[str(sensor["t_s"])] = sensor["nonzero_index_Fx_Fy_Fz_N"]
        calls.append({"images":attachments, "pads":pads})
    return {"case":case,"calls":calls,"images":images}

def main():
    OUTPUT.mkdir(exist_ok=True)
    assignments=json.loads((DATA/"presentation-scope.json").read_text())["task_pairs"]
    for task, assignment in assignments.items():
        with ZipFile(DATA/"agents"/task/"evidence.zip") as archive:
            for arm in ("A","C"):
                case=f"{assignment['seed']}-{arm}"
                record=export(archive,case)
                (OUTPUT/(case+".json")).write_text(json.dumps(record,separators=(",",":"))+"\n")
if __name__=="__main__":
    main()
