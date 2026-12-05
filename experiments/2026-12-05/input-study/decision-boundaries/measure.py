"""Measure retrospective motion -> standalone sensor boundaries from immutable pilot archives."""
import csv
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ARCHIVES = HERE.parents[2] / "2026-12-02" / "data" / "agents"
OBS = {"look_left": ("rgb_left",), "look_right": ("rgb_right",), "look_wrist": ("wrist_rgb",),
       "sense_heat": ("thermal",), "measure_depth": ("depth",), "listen": ("audio",),
       "feel_contact": ("touch_left", "touch_right")}
MOTION = {"move", "set_grip"}


def packed(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_table(name, entries):
    with (HERE / name).open("w", newline="") as f:
        w = csv.DictWriter(f, entries[0], lineterminator="\n")
        w.writeheader()
        w.writerows(entries)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def error(turn):
    return turn.get("failure") or turn["result"].get("error") or turn["result"].get("infrastructure_retry")


def skill(turn):
    return (turn.get("action") or {}).get("skill", "")


def executed_motion(turn):
    return skill(turn) in MOTION and not error(turn) and turn["simulation_after_s"] > turn["simulation_before_s"]


def analyze_case(archive, case, tab, task):
    turns = [json.loads(line) for line in archive.read(f"{case}/turns.jsonl").splitlines()]
    attempts = [json.loads(line) for line in archive.read(f"{case}/attempts.jsonl").splitlines()]
    prompts = []
    assert len(tab) == len(turns) == len(attempts)
    for i, (t, entry, at) in enumerate(zip(turns, tab, attempts), 1):
        assert t["index"] == at["index"] == int(entry["call"]) == i
        assert t["action"] == json.loads(entry["action_json"]) and t["usage"]
        assert t["submitted_utc"] == at["submitted_utc"] == entry["submitted_utc"]
        assert t["finished_utc"] == entry["finished_utc"]
        assert datetime.fromisoformat(t["submitted_utc"]) <= datetime.fromisoformat(t["finished_utc"])
        assert float(entry["sim_before_s"]) == t["simulation_before_s"]
        assert float(entry["sim_after_s"]) == t["simulation_after_s"]
        if i > 1:
            prev = turns[i-2]
            assert prev["simulation_after_s"] == t["simulation_before_s"]
            assert datetime.fromisoformat(prev["finished_utc"]) <= datetime.fromisoformat(t["submitted_utc"])
        prompt = json.loads(archive.read(f"{case}/prompt-{i:03d}.json"))
        assert sha(packed(prompt).encode()) == t["prompt_sha256"] == at["prompt_sha256"] == entry["prompt_sha256"]
        prompts.append(prompt)
    census, boundaries = [], []
    arm = case.rsplit("-", 1)[1]
    for i, current in enumerate(turns):
        previous = turns[i-1] if i else None
        name = skill(current)
        census.append(dict(task=task, arm=arm, case=case, call=i+1, skill=name,
                           previous_skill=skill(previous) if previous else "", execution_error=bool(error(current)),
                           valid_motion=bool(executed_motion(current)), standalone_sensor=name in OBS,
                           submitted_utc=current["submitted_utc"], response_utc=current["finished_utc"]))
        if name not in OBS:
            continue
        keys = set(current["action"]) - {"skill"}
        if previous is None:
            why = "first_call"
        elif error(previous):
            why = "after_error"
        elif skill(previous) in OBS:
            why = "after_another_sensor"
        elif not executed_motion(previous):
            why = "after_other"
        elif error(current) or not set(OBS[name]).issubset(current["result"].get("sensors",{})):
            why = "sensor_failed"
        elif keys:
            why = "extra_observation_parameters"
        else:
            why = "plain_motion_to_sensor"
        adj = previous is not None and executed_motion(previous)
        result = current["result"]
        sensors = result.get("sensors", {})
        target = {ch: sensors[ch]["t_s"] for ch in OBS[name] if ch in sensors}
        if i+1 < len(turns) and not error(current):
            encoded = prompts[i+1]["latest_observation"]["sensors"]
            assert {ch:encoded[ch]["t_s"] for ch in OBS[name]} == target
            for ch in OBS[name]:
                assert len(encoded[ch]) > 1
        endpoint = previous["simulation_after_s"] if adj else None
        gaps = {ch:round(t-endpoint, 6) for ch,t in target.items()} if adj else {}
        boundaries.append(dict(task=task, arm=arm, case=case,
              preceding_call=i if i else "", preceding_skill=skill(previous) if previous else "",
              preceding_motion_request_utc=previous["submitted_utc"] if adj else "",
              preceding_motion_response_utc=previous["finished_utc"] if adj else "",
              motion_end_s=endpoint if adj else "", sensor_decision=i+1, sensor_skill=name,
              sensor_request_json=packed(current["action"]), sensor_decision_request_utc=current["submitted_utc"],
              sensor_decision_response_utc=current["finished_utc"], sensor_decision_sim_s=current["simulation_before_s"],
              sensor_return_sim_s=current["simulation_after_s"], sample_times_s=packed(target),
              sample_minus_motion_end_s=packed(gaps) if adj else "",
              next_call_receiving_reading=i+2 if i+1 < len(turns) and not error(current) else "",
              next_call_request_utc=turns[i+1]["submitted_utc"] if i+1 < len(turns) and not error(current) else "",
              adjacent_valid_motion=bool(adj), classification=why, response_wall_s=current["wall_s"],
              current_prompt_sha256=current["prompt_sha256"]))
    return census, boundaries


def main():
    calls, boundaries = [], []
    archives = {}
    for ledger in sorted(ARCHIVES.glob("*/transport-calls.csv")):
        task = ledger.parent.name
        path = ledger.with_name("evidence.zip")
        groups = defaultdict(list)
        for row in rows(ledger):
            groups[row["case"]].append(row)
        assert sorted(case.rsplit("-",1)[1] for case in groups) == ["A","C"]
        with ZipFile(path) as archive:
            for case, group in groups.items():
                c, b = analyze_case(archive, case, group, task)
                calls.extend(c)
                boundaries.extend(b)
        archives[task] = {"evidence_sha256":sha(path.read_bytes()), "calls_csv_sha256":sha(ledger.read_bytes())}
    assert len(calls) == len({(c["case"], c["call"]) for c in calls}) == 112
    write_table("calls.csv", calls)
    write_table("sensor-boundaries.csv", boundaries)
    summary = []
    for arm in ("C","A"):
        for task in [*sorted(archives), "ALL"]:
            c = [r for r in calls if r["arm"] == arm and (r["task"] == task or task == "ALL")]
            b = [r for r in boundaries if r["arm"] == arm and (r["task"] == task or task == "ALL")]
            plain = [r for r in b if r["classification"] == "plain_motion_to_sensor"]
            by_skill = Counter(r["sensor_skill"] for r in plain)
            sampled_at_endpoint = sum(all(abs(v) < 1e-6 for v in json.loads(r["sample_minus_motion_end_s"]).values()) for r in plain)
            summary.append(dict(arm=arm, task=task, all_calls=len(c), valid_motions=sum(r["valid_motion"] for r in c),
                   standalone_sensor_decisions=len(b), adjacent_after_motion=sum(r["adjacent_valid_motion"] for r in b),
                   plain_adjacent=len(plain), all_requested_channels_sampled_at_endpoint=sampled_at_endpoint,
                   **{name:by_skill[name] for name in OBS}))
    write_table("counts.csv", summary)
    primary = [r for r in boundaries if r["arm"]=="C" and r["classification"]=="plain_motion_to_sensor"]
    gaps = [max(json.loads(r["sample_minus_motion_end_s"]).values()) for r in primary]
    report = {"scope":"retrospective adjacency, no E/model re-execution",
              "episodes": len({r["case"] for r in calls}), "decision_count":len(calls),
              "source_sha256":archives,"rules_sha256":sha((HERE/"protocol.md").read_bytes()),
              "C_sensor_partition":dict(Counter(r["classification"] for r in boundaries if r["arm"]=="C")),
              "C_plain_lags_s":dict(Counter(map(str,gaps))),"C_plain_pairs":len(primary)}
    (HERE/"audit.json").write_text(json.dumps(report,indent=2)+"\n")
    print((HERE/"counts.csv").read_text())
    print(report["C_sensor_partition"], report["C_plain_lags_s"])


if __name__=="__main__":
    main()
