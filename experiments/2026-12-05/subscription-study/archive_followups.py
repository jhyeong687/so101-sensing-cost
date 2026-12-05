"""Publish verified sensor-calibration, acoustic and post-rejection evidence."""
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


if __name__ == "__main__":
    acoustic()
    calibration()
    stationary()
    paths = sorted(EVIDENCE.glob("*.zip"))
    (EVIDENCE/"SHA256SUMS").write_text("".join(hashlib.sha256(p.read_bytes()).hexdigest()+"  "+p.name+"\n" for p in paths))
