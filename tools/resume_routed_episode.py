"""Resume an interrupted subscription episode at the exact unexecuted request."""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
from pathlib import Path
import tempfile

from run_astra_study import Astra, simulate, write_json
from run_registered_astra import episode_key, registration
from run_subscription_feedback import RUN


def sha(data):
    return hashlib.sha256(data).hexdigest()


def lines(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def relocate(value, old, new):
    if isinstance(value, dict):
        return {k: relocate(v, old, new) for k, v in value.items()}
    if isinstance(value, list):
        return [relocate(v, old, new) for v in value]
    if isinstance(value, str) and value.startswith(str(old) + "/"):
        return str(new) + value[len(str(old)):]
    return value


def recover(item):
    task, arm = item["task"], item["arm"]
    case = item["seed"] + "-" + arm
    group = RUN/task
    folder = group/case
    protocol = json.loads((group/"manifest.json").read_bytes())
    with (group/"run.lock").open("a") as lock, tempfile.TemporaryDirectory(prefix="astra-controller-") as work:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        original = lines(folder/"turns.jsonl")
        attempts = lines(folder/"attempts.jsonl")
        failed = original[-1]
        result = json.loads((folder/"result.json").read_bytes())
        if (result["outcome"] != "infrastructure_error" or result["calls"] != len(attempts)
                or len(attempts) != len(original) or failed.get("action") or failed.get("usage")
                or failed.get("receipt") or failed["failure"] != "model_runner_failed"
                or failed["simulation_before_s"] != failed["simulation_after_s"]
                or "workspace routing discovery failed" not in json.dumps(failed.get("messages"))):
            raise ValueError("Expected a routing interruption with no executed action or receipt")
        for prior in original[:-1]:
            if prior.get("failure") or not prior.get("usage") or prior["receipt"]["usage"] != prior["usage"]:
                raise ValueError("Cannot reconstruct non-receipted prefix")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        incident = RUN/"transport-incidents"/stamp
        stage = incident/"reconstruction"/case
        stage.parent.mkdir(parents=True)
        native = Astra(Path(work), 0, task, "event", task=="thermal_window", condition=arm)

        class Continue:
            schema_sha256 = native.schema_sha256
            index = 0

            def decide(self, prompt, images):
                self.index += 1
                if self.index <= len(original):
                    expected = original[self.index-1]
                    attempt = attempts[self.index-1]
                    if (sha(prompt.encode()) != expected["prompt_sha256"] or
                            self.schema_sha256 != expected["response_schema_sha256"] or
                            [sha(p.read_bytes()) for p in images] != expected["image_sha256"] or
                            attempt["index"] != self.index or attempt["prompt_sha256"] != expected["prompt_sha256"]):
                        raise ValueError(f"Restored request differs at {case} #{self.index}")
                    if self.index < len(original):
                        return dict(expected)
                return native.decide(prompt, images)

        simulate(episode_key(item), arm, stage, Continue(), protocol["call_limit"], protocol["history_turns"],
                 protocol["image_mode"], "event", protocol["history_media"], task=="thermal_window", protocol["sparse_touch"])
        staged_turns = lines(stage/"turns.jsonl")
        staged_attempts = lines(stage/"attempts.jsonl")
        if len(staged_turns) < len(original):
            raise ValueError("Prefix terminated before the interrupted request")
        for rebuilt, previous in zip(staged_turns, original[:-1]):
            for key in ("action","result","simulation_before_s","simulation_after_s","prompt_sha256","image_sha256","receipt"):
                if relocate(rebuilt[key],stage,folder) != previous[key]:
                    raise ValueError(f"Physical or request divergence at {case} #{previous['index']} {key}")
        for name, old_rows, rows in (("turns.jsonl",original,staged_turns),("attempts.jsonl",attempts,staged_attempts)):
            merged = old_rows[:-1] + relocate(rows[len(original)-1:],stage,folder)
            (stage/name).write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in merged))
        initial = relocate(json.loads((stage/"initial-observation.json").read_bytes()),stage,folder)
        if initial != json.loads((folder/"initial-observation.json").read_bytes()):
            raise ValueError("Initial observations differ")
        write_json(stage/"initial-observation.json",initial)
        archive = incident/task/case
        archive.parent.mkdir()
        entry = dict(task=task,case=case,failed_call=failed["index"],preserved_prefix_calls=len(original)-1,
                     submitted_utc=failed["submitted_utc"],finished_utc=failed["finished_utc"],
                     wall_s=failed["wall_s"],prompt_sha256=failed["prompt_sha256"],receipt=None,action=None,
                     provider_charge=None,original_files_sha256={p.relative_to(folder).as_posix():sha(p.read_bytes())
                         for p in sorted(folder.rglob("*")) if p.is_file()})
        folder.rename(archive)
        try:
            stage.rename(folder)
        except OSError:
            archive.rename(folder)
            raise
        write_json(incident/"incidents.json",[entry])
        print("Preserved original at",archive,flush=True)
        print("Earlier receipted calls reused:",entry["preserved_prefix_calls"],flush=True)
        if json.loads((folder/"result.json").read_bytes())["outcome"] == "infrastructure_error":
            raise RuntimeError("The new attempt ended with an infrastructure error; its ledger was retained")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case")
    args = parser.parse_args()
    item, = [row for row in registration() if row["seed"] + "-" + row["arm"] == args.case]
    recover(item)
