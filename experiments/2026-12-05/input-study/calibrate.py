"""Prepare frozen channel comparisons, then optionally query the Responses input token counter."""
import argparse
import base64
import csv
import fcntl
import json
import os
import random
import sys
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path
from time import monotonic
from urllib.error import HTTPError
from uuid import uuid4
from zipfile import ZipFile

from measure import DATA, GROUPS, HERE, compact, digest, verify_archive, write_csv

ROOT = HERE.parents[2]
SEED = 202612051
MODEL = "gpt-6.2-astra"
PHASES = ("before_contact", "peak_bilateral", "first_observed_unloaded")
VARIANTS = {"empty": (), **GROUPS, "left_pad_only": ("touch_left",), "right_pad_only": ("touch_right",),
            "all_seven": tuple(ch for group in GROUPS.values() for ch in group)}


def select_calls(frames):
    loads = []
    for turn, prompt in frames:
        pads = prompt["latest_observation"]["sensors"]
        loads.append([sum(row[3] for row in pads[ch]["nonzero_index_Fx_Fy_Fz_N"]) for ch in GROUPS["tactile"]])
    first = next(i for i, forces in enumerate(loads) if min(forces) > .01)
    before = max(i for i, forces in enumerate(loads[:first]) if max(forces) <= .01)
    peak = max(range(len(loads)), key=lambda i: min(loads[i]))
    after = next((i for i in range(peak + 1, len(loads)) if max(loads[i]) <= .01), None)
    return zip(PHASES, (before, peak, after), strict=True)


def fixed_packet(archive, case, turn, prompt, channels):
    latest = prompt["latest_observation"]
    for entry in prompt["earlier_public_turns"]:
        assert all(set(v) == {"t_s"} for v in entry["observation"].get("sensors", {}).values())
    attachments, samples = [], {}
    for channel, sample in latest["sensors"].items():
        if channel not in channels:
            continue
        sample = dict(sample)
        if "attachment" in sample:
            i = sample["attachment"] - 1
            image = archive.read(f"{case}/{turn['image_files'][i]}")
            assert digest(image) == turn["image_sha256"][i]
            attachments.append({"type": "input_image", "detail": "high",
                                "image_url": "data:image/png;base64," + base64.b64encode(image).decode("ascii")})
            sample["attachment"] = len(attachments)
        samples[channel] = sample
    assert set(channels) == set(samples)
    modified = {**prompt, "latest_observation": {**latest, "sensors": samples}}
    return modified, [{"type": "input_text", "text": compact(modified).decode("utf-8")}, *attachments]


def schedule():
    rng = random.Random(SEED)
    cases, missing = [], []
    task_pairs = json.loads((DATA / "presentation-scope.json").read_text())["task_pairs"]
    for task in sorted(task_pairs):
        case = str(task_pairs[task]["seed"]) + "-A"
        with ZipFile(DATA / "agents" / task / "evidence.zip") as archive:
            verify_archive(archive)
            turns = [json.loads(line) for line in archive.read(f"{case}/turns.jsonl").splitlines()]
            frames = [(turn, json.loads(archive.read(f"{case}/prompt-{turn['index']:03d}.json"))) for turn in turns]
            for phase, index in select_calls(frames):
                if index is None:
                    missing.append({"task": task, "case": case, "phase": phase, "reason": "no subsequent bilateral unloaded input"})
                    continue
                turn, prompt = frames[index]
                assert digest(compact(prompt)) == turn["prompt_sha256"]
                control, _ = fixed_packet(archive, case, turn, prompt, ())
                control_sha = digest(compact(control))
                batch = []
                for variant, channels in VARIANTS.items():
                    modified, content = fixed_packet(archive, case, turn, prompt, channels)
                    if variant == "all_seven":
                        assert modified == prompt
                    reconstructed_control = {**modified, "latest_observation": {**modified["latest_observation"], "sensors": {}}}
                    assert digest(compact(reconstructed_control)) == control_sha
                    request = {"model": MODEL, "instructions": archive.read("instructions.txt").decode(),
                               "input": [{"role": "user", "content": content}],
                               "text": {"format": {"type": "json_schema", "name": "robot_action", "strict": True,
                                                   "schema": json.loads(archive.read("schema.json"))}}}
                    row = {"task": task, "source_case": case, "call": turn["index"], "phase": phase,
                           "touch_time_s": prompt["latest_observation"]["sensors"]["touch_left"]["t_s"],
                           "variant": variant, "attachment_count": len(content)-1,
                           "source_prompt_sha256": turn["prompt_sha256"], "control_sha256": control_sha,
                           "request_sha256": digest(compact(request))}
                    batch.append((row, request))
                rng.shuffle(batch)
                cases.append(batch)
    rng.shuffle(cases)
    requests = [(row, request) for batch in cases for row, request in batch]
    for i, (row, request) in enumerate(requests, 1):
        row["order"] = i
    return requests, missing


def count_live(requests, out):
    sys.path.insert(0, str(ROOT / "tools"))
    from direct_astra import post, project_key
    key = project_key(ROOT / ".env.local")
    if not key:
        raise SystemExit("The experiment project key is unavailable")
    out.mkdir(exist_ok=True, parents=True)
    log = out / "input-counts.jsonl"
    with (out / "count.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        prior = {}
        if log.exists():
            for line in log.read_text().splitlines():
                row = json.loads(line)
                order = row["order"]
                if not (1 <= order <= len(requests)) or row["request_sha256"] != requests[order - 1][0]["request_sha256"]:
                    raise ValueError("Counter schedule changed; keep this ledger with its original study")
                if "input_tokens" in row:
                    if order in prior:
                        raise ValueError("Duplicate completed input count")
                    prior[order] = row
        with log.open("a") as file:
            for row, request in requests:
                if row["order"] in prior:
                    continue
                trace = str(uuid4())
                event = {**row, "client_request_id": trace,
                         "submitted_utc": datetime.now(timezone.utc).isoformat()}
                t0 = monotonic()
                try:
                    response, request_id = post("/input_tokens", request, key, trace)
                    tokens = response["input_tokens"]
                    if type(tokens) is not int or tokens < 1 or not request_id:
                        raise ValueError("Invalid token-count receipt")
                    event.update(input_tokens=tokens, provider_request_id=request_id)
                except (HTTPError, HTTPException, OSError, ValueError, KeyError, TypeError) as exc:
                    event["failure"] = type(exc).__name__
                    if isinstance(exc, HTTPError):
                        event.update(http_status=exc.code, error_request_id=exc.headers.get("x-request-id"))
                        exc.close()
                event["count_endpoint_wall_s"] = round(monotonic() - t0, 6)
                file.write(json.dumps(event, ensure_ascii=False) + "\n")
                file.flush()
                os.fsync(file.fileno())
                if "failure" in event:
                    raise SystemExit(f"Token count interrupted at row {event['order']}: {event['failure']}")
                prior[row["order"]] = event
        rows = sorted(prior.values(), key=lambda r: r["order"])
        baseline = {(r["source_case"], r["call"]): r["input_tokens"] for r in rows if r["variant"] == "empty"}
        results = [{"order": r["order"], "task": r["task"], "call": r["call"], "phase": r["phase"],
                    "variant": r["variant"], "input_tokens": r["input_tokens"],
                    "delta_input_tokens_vs_empty": r["input_tokens"] - baseline[r["source_case"], r["call"]],
                    "count_endpoint_wall_s": r["count_endpoint_wall_s"],
                    "provider_request_id": r["provider_request_id"]} for r in rows]
        path = out / "paired-token-deltas.csv"
        tmp = path.with_suffix(".tmp")
        with tmp.open("w", newline="") as f:
            writer = csv.DictWriter(f, results[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(results)
        tmp.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count-live", metavar="OUTPUT_FOLDER", type=Path,
                        help="Send input counts to the official endpoint and retain receipts")
    args = parser.parse_args()
    requests, missing = schedule()
    rows = [row for row, _ in requests]
    if args.count_live:
        with (HERE / "counter-schedule.csv").open() as file:
            published = list(csv.DictReader(file))
        if published != [{k: str(v) for k, v in r.items()} for r in rows]:
            raise ValueError("Frozen counter schedule differs")
        count_live(requests, args.count_live)
    else:
        write_csv("counter-schedule.csv", rows)
        summary = {"randomization_seed": SEED, "contexts": len(rows) // len(VARIANTS),
                   "variants_per_context": len(VARIANTS), "prepared_queries": len(rows),
                   "new_provider_requests": 0, "missing_phases": missing}
        (HERE / "counter-design.json").write_text(json.dumps(summary, indent=2) + "\n")
        print(json.dumps(summary))


if __name__ == "__main__":
    main()
