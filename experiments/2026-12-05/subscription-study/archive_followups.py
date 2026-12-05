"""Publish verified sensor-calibration, acoustic and post-rejection evidence."""
import csv
import hashlib
import json
from zipfile import ZIP_DEFLATED, ZipFile

from analyze import HERE, ROOT, write_csv
from summarize_astra_study import per_call

RUNS = ROOT / "runs"
EVIDENCE = HERE / "evidence"


def load(path):
    return json.loads(path.read_bytes())


def package(name, items):
    paths = sorted(items)
    out = EVIDENCE / (name + ".zip")
    tmp = out.with_suffix(".partial")
    EVIDENCE.mkdir(exist_ok=True)
    with ZipFile(tmp, "w", compression=ZIP_DEFLATED) as archive:
        hashes = []
        for member, path in paths:
            data = path.read_bytes()
            archive.writestr(member, data)
            hashes.append(hashlib.sha256(data).hexdigest() + "  " + member)
        archive.writestr("SHA256SUMS", "\n".join(hashes) + "\n")
    with ZipFile(tmp) as archive:
        if len(archive.namelist()) != len(set(archive.namelist())) or archive.testzip():
            raise ValueError(f"Archive verification failed in {tmp}")
        for entry in archive.read("SHA256SUMS").decode().splitlines():
            wanted, member = entry.split("  ", 1)
            if hashlib.sha256(archive.read(member)).hexdigest() != wanted:
                raise ValueError(f"Digest mismatch for {member}")
    tmp.replace(out)


def include_files(root, patterns):
    files = set()
    for pattern in patterns:
        files.update(path for path in root.glob(pattern) if path.is_file())
    return [(p.relative_to(root).as_posix(), p) for p in files]


def acoustic():
    root = RUNS/"2026-12-05-astra-grip"
    outcomes = load(root/"results.json")
    worlds = load(root/"manifest.json")["worlds"]
    if len(outcomes) != 12 or len(worlds) != 6:
        raise ValueError("Incomplete acoustic comparison")
    calls = []
    for i, scene in enumerate(worlds, 1):
        folder = root/f"scene-{i:02d}"
        rows = load(folder/"result.json")
        if (rows != outcomes[(i-1)*2:i*2] or {r["mode"] for r in rows} != {"fresh","stale"}
                or rows[0]["decision1"] != rows[1]["decision1"]
                or rows[0]["gate2_state_sha256"] != rows[1]["gate2_state_sha256"]):
            raise ValueError("Unmatched grip trajectories")
        first = sorted((folder/"first").glob("mic-*.png"))
        for label in ["first"] + ([] if rows[0]["decision1"] == "release" else scene["arms"]):
            step = folder/label
            attempt, result = load(step/"attempt.json"), load(step/"response.json")
            paths = first if label == "first" else first + sorted(step.glob("mic-*.png"))
            if [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths] != attempt["image_sha256"]:
                raise ValueError("Acoustic attachment mismatch")
            expected = rows[0]["decision1"] if label == "first" else next(r["decision2"] for r in rows if r["mode"] == label)
            if expected != result["action"]["action"] or result["receipt"] != {"type":"turn.completed","usage":result["usage"]}:
                raise ValueError("Recorded sound decision differs from the applied action")
            calls.append(dict(scene=i,seed=scene["seed"],stiffness_N_m=scene["stiffness"],branch=label,
                              decision=expected,model_wall_s=result["wall_s"],input_tokens=result["usage"]["input_tokens"],
                              output_tokens=result["usage"]["output_tokens"],estimated_usd=per_call(result["usage"]),
                              prompt_sha256=attempt["prompt_sha256"]))
    write_csv(HERE/"acoustic-calls.csv", calls)
    write_csv(HERE/"acoustic-actions.csv", outcomes)
    package("acoustic-decisions", include_files(root, ("manifest.json","results.json","scene-*/*.json","scene-*/*/*.json",
                                                       "scene-*/*/*.png","scene-*/*/*.wav")))


def stationary():
    root = RUNS/"2026-12-05-stationary-feedback"
    outcomes = load(root/"results.json")
    if len({r["case"] for r in outcomes}) != 8:
        raise ValueError("Missing assignment in recovery experiment")
    fields = ("case","task","mode","status","rejection_call","skill","accepted","physical_progress","tcp_change_mm",
              "gap_change_mm","added_channels","model_wall_s","state_sha256","prompt_sha256")
    for r in outcomes:
        if r["status"] == "no_eligible_rejection":
            continue
        folder = root/r["case"].split("-")[0]/r["mode"]
        attempt, reply = load(folder/"attempt.json"), load(folder/"response.json")
        if (load(folder/"physical-outcome.json") != r or hashlib.sha256((folder/"prompt.json").read_bytes()).hexdigest() != r["prompt_sha256"]
                or [hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.glob("input-*.png"))] != attempt["image_sha256"]
                or reply.get("usage") != r["usage"] or reply["receipt"].get("type") != "turn.completed"):
            raise ValueError("Recovery evidence mismatch")
    write_csv(HERE/"recovery-actions.csv", [{k:r.get(k) for k in fields} for r in outcomes])
    package("stationary-recovery", include_files(root, ("results.json","*/*/*.json","*/*/input-*.png")))


def calibration():
    root = RUNS/"2026-12-05-subscription-inputs"
    summary = load(root/"summary.json")
    if (summary["valid_receipts"] != 121 or summary["complete_paired_contexts"] != 11 or
            not (HERE.parent/"input-study/subscription-receipts.csv").exists()):
        raise ValueError("Complete and verify sensor receipts before packaging")
    package("sensor-calibration", include_files(root, ("manifest.json","summary.json","trial-*/attempt.json","trial-*/result.json")))


def routing():
    """Retain the exact interrupted request, error and images without counting its prefix twice."""
    root = RUNS/"2026-12-05-subscription"
    members = {}
    for manifest in sorted((root/"transport-incidents").glob("*/incidents.json")):
        prefix = manifest.parent.name+"/"
        members[prefix+"incidents.json"] = manifest
        for row in load(manifest):
            index = row.get("failed_call",1)
            case = row["task"]+"/"+row["case"]+"/"
            origin = manifest.parent/case
            prompt = f"prompt-{index:03d}.json"
            turn = json.loads((origin/"turns.jsonl").read_bytes().splitlines()[index-1])
            wire = json.dumps(load(origin/prompt),ensure_ascii=False,separators=(",",":")).encode()
            if hashlib.sha256(wire).hexdigest() != row["prompt_sha256"] or turn.get("action") or turn.get("usage"):
                raise ValueError("Invalid interrupted request in "+case)
            for name in [prompt,"attempts.jsonl", *turn["image_files"]]:
                path = origin/name
                if hashlib.sha256(path.read_bytes()).hexdigest() != row["original_files_sha256"][name]:
                    raise ValueError("Original routing evidence changed: "+name)
                members[prefix+case+name] = path
            # Earlier receipted turns are already in the task archive. Preserve only the failed reply here.
            path = manifest.parent/(row["case"]+"-failed-turn.json")
            path.write_text(json.dumps(turn,ensure_ascii=False,indent=2)+"\n")
            members[prefix+case+"failed-turn.json"] = path
    package("routing-incidents",members.items())


def publish_usage():
    """Count completed native model turns once, including the shared first grip."""
    with (HERE / "episodes.csv").open() as f:
        assignments = list(csv.DictReader(f))
    groups = {"full_tasks": [], "sensor_calibration": [], "acoustic_redecision": [], "stationary_recovery": []}
    for row in assignments:
        ledger = RUNS / "2026-12-05-subscription" / row["task"] / (row["seed"] + "-" + row["condition"]) / "turns.jsonl"
        groups["full_tasks"].extend(json.loads(line) for line in ledger.read_bytes().splitlines())
    groups["sensor_calibration"] = [load(p) for p in sorted((RUNS / "2026-12-05-subscription-inputs").glob("trial-*/result.json"))]
    groups["acoustic_redecision"] = [load(p) for p in sorted((RUNS / "2026-12-05-astra-grip").glob("scene-*/*/response.json"))]
    groups["stationary_recovery"] = [load(p) for p in sorted((RUNS / "2026-12-05-stationary-feedback").glob("*/*/response.json"))]
    setup = RUNS / "2026-12-05-subscription-calibration"
    groups["engineering_checks"] = [json.loads(line) for p in sorted(setup.glob("*/turns.jsonl"))
                                     for line in p.read_bytes().splitlines()]
    groups["engineering_checks"].extend(load(p) for p in sorted((RUNS / "2026-12-05-subscription/routing-checks").glob("*.json")))
    rows = []
    for study, turns in groups.items():
        for turn in turns:
            if turn.get("receipt") != {"type": "turn.completed", "usage": turn["usage"]}:
                raise ValueError(f"Unverified model usage in {study}")
        amounts = [turn["usage"] for turn in turns]
        row = {"study": study, "completed_calls": len(amounts)}
        for field in ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens"):
            row[field] = sum(u[field] for u in amounts)
        row["estimated_usd"] = sum(per_call(u) for u in amounts)
        rows.append(row)
    write_csv(HERE / "study-usage.csv", rows)


if __name__ == "__main__":
    acoustic()
    calibration()
    stationary()
    routing()
    publish_usage()
    paths = sorted(EVIDENCE.glob("*.zip"))
    (EVIDENCE/"SHA256SUMS").write_text("".join(hashlib.sha256(p.read_bytes()).hexdigest()+"  "+p.name+"\n" for p in paths))
