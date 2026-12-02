"""Extract the inputs, selected command's feedback and task instruction from verified pilot calls."""
import base64
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "experiments/2026-12-02/data"
OUTPUT = ROOT / "docs/media/astra-inputs"


def export(archive, case):
    images = {}
    calls = []
    fixed_mission = None
    goal = None
    for line in archive.read(f"{case}/turns.jsonl").splitlines():
        turn = json.loads(line)
        prompt = json.loads(archive.read(f"{case}/prompt-{turn['index']:03d}.json"))
        wire = json.dumps(prompt, ensure_ascii=False, separators=(",", ":")).encode()
        assert hashlib.sha256(wire).hexdigest() == turn["prompt_sha256"]
        mission = prompt["mission"]
        assert fixed_mission is None or fixed_mission == mission
        fixed_mission = mission
        assert goal is None or goal == mission["goal"]
        goal = mission["goal"]
        latest = prompt["latest_observation"]
        history = [entry["observation"] for entry in prompt["earlier_public_turns"] if "observation" in entry]
        sources = {}
        pads = {}
        for observation, origin in [*((o, "history") for o in history), (latest, "latest")]:
            for channel, sample in observation.get("sensors", {}).items():
                if "attachment" in sample:
                    sources[sample["attachment"]] = (channel, sample["t_s"], origin)
                if "nonzero_index_Fx_Fy_Fz_N" in sample:
                    pads.setdefault(channel, {})[str(sample["t_s"])] = sample["nonzero_index_Fx_Fy_Fz_N"]
        attachments = []
        assert set(sources) == set(range(1, len(turn["image_files"]) + 1))
        for slot, (path, digest) in enumerate(zip(turn["image_files"], turn["image_sha256"], strict=True), 1):
            payload = archive.read(f"{case}/{path}")
            assert hashlib.sha256(payload).hexdigest() == digest
            name = Path(path).stem.split("-", 1)[1]
            channel, stamp, origin = sources[slot]
            assert name == channel or (name, channel) == ("thermal-crop", "thermal")
            attachments.append([name, digest, stamp, origin])
            if digest not in images:
                images[digest] = base64.b64encode(payload).decode("ascii")
        result = turn["result"]
        state = latest.get("robot", latest)
        feedback = {k: result[k] for k in ("terminal", "success", "reason", "error", "tcp_error_m", "gripper_gap_mm") if k in result}
        feedback["sensor_times"] = {k: v["t_s"] for k, v in result.get("sensors", {}).items()}
        calls.append({"images": attachments, "pads": pads,
                      "latest_observation": latest, "earlier_public_turns": prompt["earlier_public_turns"],
                      "state": {k: state[k] for k in ("sim_t_s", "ee_m", "gripper_gap_mm") if k in state},
                      "prior_error": latest.get("error"), "result": feedback})
    return {"case": case, "mission": fixed_mission, "goal": goal, "handling_rule": mission.get("handling_rule"),
            "calls": calls, "images": images}


def main():
    OUTPUT.mkdir(exist_ok=True)
    assignments = json.loads((DATA / "presentation-scope.json").read_text())["task_pairs"]
    for task, assignment in assignments.items():
        with ZipFile(DATA / "agents" / task / "evidence.zip") as archive:
            for arm in ("A", "C"):
                case = f"{assignment['seed']}-{arm}"
                record = export(archive, case)
                (OUTPUT / (case + ".json")).write_text(json.dumps(record, separators=(",", ":"), ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
