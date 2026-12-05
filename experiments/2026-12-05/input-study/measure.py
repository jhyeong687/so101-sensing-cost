"""Measure the archived caller's seven sensor groups, including retained and repeated observations."""
import csv
import hashlib
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path
from statistics import median
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[1] / "2026-12-02" / "data"
GROUPS = {
    "rgb_left": ("rgb_left",), "rgb_right": ("rgb_right",), "wrist_rgb": ("wrist_rgb",),
    "depth": ("depth",), "thermal": ("thermal",), "audio": ("audio",),
    "tactile": ("touch_left", "touch_right"),
}
SKILLS = dict(zip(GROUPS, ("look_left", "look_right", "look_wrist", "measure_depth", "sense_heat",
                           "listen", "feel_contact"), strict=True))
RAW_KEYS = {"attachment", "nonzero_index_Fx_Fy_Fz_N", "xyz_N"}
CONDITIONS = ("A", "C")


def compact(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_csv(name, rows):
    with (HERE / name).open("w", newline="", encoding="utf-8") as dest:
        writer = csv.DictWriter(dest, rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def verify_archive(archive):
    records = dict()
    for line in archive.read("SHA256SUMS").decode().splitlines():
        expected, name = line.split("  ", 1)
        assert name not in records
        records[name] = expected
        assert digest(archive.read(name)) == expected, name
    assert set(records) | {"SHA256SUMS"} == set(archive.namelist())
    return len(records)


def measure_call(archive, case, turn, prompt, seen, raw_pads):
    earlier = [entry["observation"] for entry in prompt["earlier_public_turns"]]
    latest = prompt["latest_observation"]
    observations = [("history", raw.get("sensors", {})) for raw in earlier]
    observations.append(("latest", latest.get("sensors", {})))
    references = set()
    rows = []
    for group, channels in GROUPS.items():
        latest_times, history_times, stamp_only = [], [], []
        png_bytes = raw_json_bytes = stamp_json_bytes = 0
        dense_tactile_bytes = sparse_tactile_bytes = taxel_vectors = 0
        for origin, channels_here in observations:
            present = [ch for ch in channels if ch in channels_here]
            if not present:
                continue
            # Both pads were submitted together in this study; count one tactile read.
            assert len(present) == len(channels)
            stamps = {channels_here[ch]["t_s"] for ch in present}
            raw_flags = {bool(RAW_KEYS.intersection(channels_here[ch])) for ch in present}
            assert len(stamps) == len(raw_flags) == 1
            stamp = stamps.pop()
            is_raw = raw_flags.pop()
            target = latest_times if origin == "latest" else history_times
            (target if is_raw else stamp_only).append(stamp)
            for channel in present:
                sample = channels_here[channel]
                size = len(compact(channel)) + 1 + len(compact(sample))
                if not is_raw:
                    assert set(sample) == {"t_s"} and origin == "history"
                    stamp_json_bytes += size
                    continue
                raw_json_bytes += size
                if "attachment" in sample:
                    slot = sample["attachment"]
                    assert slot not in references
                    references.add(slot)
                    path = turn["image_files"][slot-1]
                    source = Path(path).stem.split("-", 1)[1]
                    assert source == channel or (source, channel) == ("thermal-crop", "thermal")
                    png = archive.read(f"{case}/{path}")
                    assert png.startswith(b"\x89PNG\r\n\x1a\n")
                    assert digest(png) == turn["image_sha256"][slot-1], (case, slot)
                    png_bytes += len(png)
                else:
                    assert group == "tactile"
                    count = sample["taxel_count"]
                    sparse_array = sample["nonzero_index_Fx_Fy_Fz_N"]
                    dense = [[0., 0., 0.] for _ in range(count)]
                    assert count == 77
                    assert len({r[0] for r in sparse_array}) == len(sparse_array)
                    for index, fx, fy, fz in sparse_array:
                        assert 0 <= index < count
                        dense[index] = [fx, fy, fz]
                    assert [[i, *vec] for i, vec in enumerate(dense) if any(vec)] == sparse_array
                    dense_sample = raw_pads[(channel, sample["t_s"])]
                    assert dense == dense_sample["xyz_N"]
                    dense_tactile_bytes += len(compact(channel)) + 1 + len(compact(dense_sample))
                    sparse_tactile_bytes += size
                    taxel_vectors += count
        assert len(latest_times) <= 1
        new = any((group, stamp) not in seen for stamp in latest_times)
        repeated = bool(latest_times) and not new
        seen.update((group, stamp) for stamp in latest_times)
        rows.append({
            "group": group, "chosen_sensor_skill": int(turn["action"]["skill"] == SKILLS[group]),
            "submitted": int(bool(latest_times or history_times)), "latest": int(bool(latest_times)),
            "first_submitted_latest": int(new), "repeated_latest": int(repeated),
            "history": int(bool(history_times)), "history_only": int(bool(history_times) and not latest_times),
            "latest_times_s": compact(latest_times).decode(), "history_times_s": compact(history_times).decode(),
            "timestamps_only_mentions": len(stamp_only), "png_bytes": png_bytes,
            "sensor_value_json_bytes": raw_json_bytes, "timestamp_only_json_bytes": stamp_json_bytes,
            "source_payload_bytes": png_bytes + raw_json_bytes, "tactile_vectors_in_payload": taxel_vectors,
            "sparse_tactile_json_bytes": sparse_tactile_bytes, "dense_tactile_json_bytes": dense_tactile_bytes,
        })
    assert references == set(range(1, len(turn["image_files"]) + 1))
    return rows


def read_task(task, assignment):
    evidence = DATA / "agents" / task
    with (evidence / "transport-calls.csv").open() as ref:
        canonical = {(r["case"], int(r["call"])): r for r in csv.DictReader(ref)}
    exposures, calls = [], []
    with ZipFile(evidence / "evidence.zip") as archive:
        members = verify_archive(archive)
        for arm in CONDITIONS:
            seen = set()
            case = f"{assignment['seed']}-{arm}"
            attempts, turns = (
                [json.loads(line) for line in archive.read(f"{case}/{name}.jsonl").splitlines()]
                for name in ("attempts", "turns")
            )
            initial = json.loads(archive.read(f"{case}/initial-observation.json"))
            raw_pads = {}
            for obs in [initial, *(turn["result"] for turn in turns)]:
                for ch, sample in obs.get("sensors", {}).items():
                    if ch in GROUPS["tactile"]:
                        key = (ch, sample["t_s"])
                        assert key not in raw_pads or raw_pads[key] == sample
                        raw_pads[key] = sample
            for step, (attempt, turn) in enumerate(zip(attempts, turns, strict=True), start=1):
                assert attempt["index"] == turn["index"] == step
                for field in ("prompt_sha256", "image_files", "image_sha256"):
                    assert attempt[field] == turn[field]
                assert turn["usage"] == turn["receipt"]["usage"]
                prompt = json.loads(archive.read(f"{case}/prompt-{step:03d}.json"))
                raw = compact(prompt)
                baseline = canonical.pop((case, step))
                assert digest(raw) == attempt["prompt_sha256"] == baseline["prompt_sha256"]
                assert baseline["action"] == turn["action"]["skill"]
                assert float(baseline["response_wall_s"]) == turn["wall_s"]
                assert int(baseline["input"]) == turn["usage"]["input_tokens"]
                identity = {"task": task, "arm": arm, "seed": assignment["seed"], "call": step}
                measured = measure_call(archive, case, turn, prompt, seen, raw_pads)
                expected_fresh = json.loads(baseline["new_sample_times_s"])
                expected_repeated = json.loads(baseline["repeated_sample_times_s"])
                expected_history = json.loads(baseline["history_raw_times_s"])
                for r in measured:
                    channels = GROUPS[r["group"]]
                    for ch in channels:
                        assert r["first_submitted_latest"] == (ch in expected_fresh)
                        assert r["repeated_latest"] == (ch in expected_repeated)
                        assert json.loads(r["history_times_s"]) == expected_history.get(ch, [])
                    exposures.append({**identity, **r})
                calls.append({**identity, "action": baseline["action"], "model_runner_wall_s": turn["wall_s"],
                              "input_tokens": turn["usage"]["input_tokens"],
                              "output_tokens": turn["usage"]["output_tokens"],
                              "rate_card_usd": baseline["usd"], "http_statuses_in_stderr": baseline["http_codes"],
                              "distinct_groups_submitted": sum(r["submitted"] for r in measured),
                              "prompt_utf8_bytes": len(raw), "png_attachments": len(turn["image_files"]),
                              "png_bytes": sum(r["png_bytes"] for r in measured),
                              "prompt_sha256": digest(raw)})
        assert not canonical
    return exposures, calls, {"archive_sha256": digest((evidence / "evidence.zip").read_bytes()),
                               "verified_manifest_members": members}


def summarize(exposures, calls, tasks):
    rows = []
    for task in [*tasks, "all"]:
        for arm in CONDITIONS:
            decisions = [c for c in calls if (task == "all" or c["task"] == task) and c["arm"] == arm]
            group_rows = [r for r in exposures if (task == "all" or r["task"] == task) and r["arm"] == arm]
            all_bytes = sum(r["source_payload_bytes"] for r in group_rows)
            for group in GROUPS:
                selected = [r for r in group_rows if r["group"] == group]
                outgoing = [c for c in decisions if c["action"] == SKILLS[group]]
                values = {k: sum(r[k] for r in selected) for k in (
                    "chosen_sensor_skill", "submitted", "latest", "first_submitted_latest", "repeated_latest",
                    "history", "history_only", "timestamps_only_mentions", "png_bytes", "sensor_value_json_bytes",
                    "timestamp_only_json_bytes", "source_payload_bytes", "sparse_tactile_json_bytes",
                    "dense_tactile_json_bytes", "tactile_vectors_in_payload")}
                assert len(selected) == len(decisions)
                assert len(outgoing) == values["chosen_sensor_skill"]
                rows.append({"task": task, "arm": arm, "group": group, "calls": len(decisions), **values,
                             "absent_calls": len(decisions) - values["submitted"],
                             "source_payload_share_pct": round(100 * values["source_payload_bytes"]/all_bytes, 4),
                             "choosing_skill_wall_median_s": round(median(c["model_runner_wall_s"] for c in outgoing), 3) if outgoing else "",
                             "choosing_skill_cost_usd_sum": str(sum(Decimal(c["rate_card_usd"]) for c in outgoing)) if outgoing else ""})
    return rows


def main():
    tasks = json.loads((DATA / "presentation-scope.json").read_text())["task_pairs"]
    exposures, calls, archives = [], [], {}
    for task, assignment in tasks.items():
        task_groups, task_calls, archives[task] = read_task(task, assignment)
        exposures.extend(task_groups)
        calls.extend(task_calls)
    assert len(calls) == 112 and len(exposures) == len(calls) * len(GROUPS)
    write_csv("call-groups.csv", exposures)
    write_csv("calls.csv", calls)
    write_csv("group-summary.csv", summarize(exposures, calls, tasks))
    report = {"study": "archived matched pilot", "episodes": len(tasks)*2, "new_api_calls": 0,
              "verified_prompts": len(calls), "verified_png_references": sum(c["png_attachments"] for c in calls),
              "all_sensor_groups": list(GROUPS), "calls_by_arm": dict(Counter(c["arm"] for c in calls)),
              "archives": archives}
    (HERE / "verification.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
