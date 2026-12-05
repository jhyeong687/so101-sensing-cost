"""Archive development-only Responses packets and verify portability without calling an API."""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

from audit_astra_packets import audit
from check_direct_study import scene_check
from run_astra_study import ROOT, write_json
from run_registered_astra import manifest


def main():
    tasks = ("can_transfer", "thermal_window")
    rows = [{"task": task, "seed": str(2026155100 + i), "arm": arm,
             "fixture": "labelled/open" if task == "can_transfer" else "early_hot"}
            for i, task in enumerate(tasks) for arm in "ACE"]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "raw"
        root.mkdir()
        config = manifest(rows)
        write_json(root / "manifest.json", config)
        for row in rows:
            scene_check((root, row))  # Scripted transport, genuine sensor packets.
        # Retain the last episode at its second request boundary, before a response is available.
        partial = root / tasks[1] / (rows[-1]["seed"] + "-E")
        (partial / "result.json").unlink()
        turns = partial / "turns.jsonl"
        turns.write_bytes(turns.read_bytes().splitlines(keepends=True)[0])
        local = audit(root)
        assert local["attempts"] == 12 and local["receipts"] == local["verified_wire_requests"] == 11
        assert local["in_flight"] == 1 and local["captured_cases"] == local["assigned_cases"] == 6
        out = Path(tmp) / "evidence.zip"
        cmd = [sys.executable, str(ROOT / "tools/archive_astra_evidence.py"), str(root), str(out)]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
        digest = hashlib.sha256(out.read_bytes()).digest()
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
        assert hashlib.sha256(out.read_bytes()).digest() == digest
        public = Path(tmp) / "unpacked"
        with ZipFile(out) as files:
            assert files.testzip() is None
            assert all(not n.endswith(".sqlite3") for n in files.namelist())
            for line in files.read("SHA256SUMS").decode().splitlines():
                sha, name = line.split("  ", 1)
                assert hashlib.sha256(files.read(name)).hexdigest() == sha
                if name.endswith((".json", ".jsonl", ".txt")):
                    data = files.read(name)
                    assert str(root).encode() not in data and b'mock-request' not in data
                    assert b'"request_id"' not in data and b'"client_request_id"' not in data
            files.extractall(public)
        assert audit(public) == local
        example = public / tasks[0] / (rows[0]["seed"] + "-A") / "turns.jsonl"
        lines = example.read_text().splitlines()
        first = json.loads(lines[0])
        assert first["receipt"]["usage"]["input_tokens"] == 7000
        assert '"request_id"' in (root / example.relative_to(public)).read_text()
        first["wire_sha256"] = "0" * 64
        example.write_text("\n".join([json.dumps(first), *lines[1:]]) + "\n")
        try:
            audit(public)
        except ValueError as error:
            assert "Direct request body mismatch" in str(error)
        else:
            raise AssertionError("Altered HTTP request digest went undetected")
    print("Verified six development A/C/E packet sets, 11 scripted responses and one pending call; external API calls: 0")


if __name__ == "__main__":
    main()
