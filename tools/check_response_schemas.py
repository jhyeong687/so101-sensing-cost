"""Check schema dispatch without calling a model, then check field exposure against the frozen pilot."""
import hashlib
import json
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import run_astra_study as runner


def check_dispatch(root):
    observed = {}

    def inspect(key, condition, case, agent, *args):
        schema = Path(agent.command[agent.command.index("--output-schema") + 1])
        assert hashlib.sha256(schema.read_bytes()).hexdigest() == agent.schema_sha256
        observed[condition] = schema.read_bytes()
        return {"outcome": "test_only"}

    args = ["run_astra_study", "--out", str(root / "check"), "--condition", "ABCD", "--task",
            "thermal_window", "--seeds-per-stratum", "1", "--select-heat-detail", "--engineering"]
    with patch.object(sys, "argv", args), patch.object(runner, "simulate", side_effect=inspect):
        assert runner.main() == 0
    assert set(observed) == set("ABCD") and observed["A"] == observed["C"]
    archive = root / "check.zip"
    subprocess.run([sys.executable, str(runner.ROOT / "tools/archive_astra_evidence.py"),
                    str(root / "check"), str(archive)], check=True, stdout=subprocess.DEVNULL)
    with ZipFile(archive) as files:
        mapping = json.loads(files.read("manifest.json"))["response_schema_files"]
        for arm, body in observed.items():
            assert files.read(mapping[arm]) == body
            schema = json.loads(body)
            fields = schema["properties"]
            assert set(schema["required"]) == set(fields) and schema["additionalProperties"] is False
            assert ("valid_facts" in fields) == (arm == "D")
            assert ("choices" in fields) == ("select_kit" in fields["skill"]["enum"]) == (arm == "B")
            assert {"at_s", "roi_at_least_C", "detail"}.issubset(fields)


def check_recorded_actions(root):
    data = runner.ROOT / "experiments/2026-12-02/data"
    tasks = json.loads((data / "presentation-scope.json").read_text())["task_pairs"]
    checked = rejected = 0
    by_arm = Counter()
    for task, pair in tasks.items():
        with ZipFile(data / "agents" / task / "evidence.zip") as archive:
            for arm in pair["order"]:
                agent = runner.Astra(root, 0, task, select_heat_detail=task == "thermal_window", condition=arm)
                source = Path(agent.command[agent.command.index("--output-schema") + 1])
                fields = json.loads(source.read_bytes())["properties"]
                for line in archive.read(f"{pair['seed']}-{arm}/turns.jsonl").splitlines():
                    turn = json.loads(line)
                    action = turn["action"]  # Null placeholders were removed by the recorded parser.
                    assert action["skill"] in fields["skill"]["enum"]
                    extra = set(action) - fields.keys()
                    if extra:
                        assert extra == {"valid_facts"}
                        assert turn["result"]["error"] == "Combine no other skill or parameters with this request"
                        by_arm[arm] += 1
                        rejected += 1
                    checked += 1
    assert (checked, rejected, by_arm) == (112, 7, {"A": 4, "C": 3})
    print(f"{checked} archived actions checked; {rejected} contained the unsupported field")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check_dispatch(Path(tmp))
        check_recorded_actions(Path(tmp))
