"""Create a portable, checksummed evidence snapshot without local account paths."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import zipfile

from audit_astra_packets import audit, case_paths


PRIVATE_TRANSPORT_FIELDS = {"request_id", "response_id", "client_request_id", "input_count_request_id", "error_request_id"}


def portable(value):
    if isinstance(value,list):
        return [portable(item) for item in value]
    if isinstance(value,dict):
        return {k: ("observations/" + Path(v).name if k == "image" else portable(v))
                for k, v in value.items() if k not in PRIVATE_TRANSPORT_FIELDS}
    return value


def portable_line(line):
    record = json.loads(line)
    cleaned = portable(record)
    return line if cleaned == record else json.dumps(cleaned, ensure_ascii=False).encode()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("run",type=Path)
    p.add_argument("archive",type=Path)
    args=p.parse_args()
    folder=args.run.resolve()
    args.archive.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.archive.parent) as tmp:
        root=Path(tmp)/"evidence"
        root.mkdir()
        checks={}
        def save(rel,content):
            name=rel.as_posix()
            dest=root/rel; dest.parent.mkdir(parents=True,exist_ok=True); dest.write_bytes(content)
            checks[name]=hashlib.sha256(content).hexdigest()
        manifest = json.loads((folder / "manifest.json").read_text())
        direct = manifest.get("backend") == "direct_responses"
        save(Path("manifest.json"), (folder / "manifest.json").read_bytes())
        if not direct:
            schema_files = set(manifest.get("response_schema_files", {"all": "schema.json"}).values())
            if not schema_files.issubset(path.name for path in folder.glob("schema*.json")):
                raise ValueError("A registered response schema is missing from the run directory")
            for name in ("instructions.txt", *sorted(schema_files)):
                save(Path(name), (folder / name).read_bytes())
        for case in case_paths(folder, manifest):
            requests=case/"attempts.jsonl"
            if not requests.exists(): continue
            if direct:
                contract = case.parent / "contracts" / case.name[-1]
                for name in ("instructions.txt", "schema.json"):
                    path = contract / name
                    rel = path.relative_to(folder)
                    if rel.as_posix() not in checks:
                        save(rel, path.read_bytes())
            captured=requests.read_bytes().splitlines()
            finished=(case/"turns.jsonl").read_bytes().splitlines()[:len(captured)] if (case/"turns.jsonl").exists() else []
            batch=[("initial-observation.json",json.dumps(portable(json.loads((case/"initial-observation.json").read_text())),ensure_ascii=False).encode())]
            batch.append(("attempts.jsonl", b"\n".join(map(portable_line, captured)) + b"\n"))
            if finished:
                batch.append(("turns.jsonl", b"\n".join(json.dumps(portable(json.loads(line)),ensure_ascii=False).encode() for line in finished)+b"\n"))
            grading=case/"result.json"
            if grading.exists() and json.loads(grading.read_text())["calls"]==len(finished):
                batch.append(("result.json", portable_line(grading.read_bytes())))
            for attempt in map(json.loads,captured):
                filename=f"prompt-{attempt['index']:03d}.json"
                batch.append((filename,(case/filename).read_bytes()))
            for name,content in batch:
                save(case.relative_to(folder)/name,content)
            for sub in ("observations","atlases"):
                for img in sorted((case/sub).glob("*.png")):
                    save(img.relative_to(folder),img.read_bytes())
        stats=audit(root)
        save(Path("audit.json"),json.dumps(stats,indent=2).encode())
        (root/"SHA256SUMS").write_text("".join(f"{v}  {k}\n" for k,v in sorted(checks.items())))
        target=Path(tmp)/"evidence.zip"
        with zipfile.ZipFile(target,"w",zipfile.ZIP_DEFLATED,compresslevel=3) as archive:
            for p in sorted(root.rglob("*")):
                if p.is_file():
                    # Use stable member timestamps so an unchanged cohort has an identical archive.
                    member = zipfile.ZipInfo(p.relative_to(root).as_posix())
                    member.compress_type = zipfile.ZIP_DEFLATED
                    member.external_attr = 0o100644 << 16
                    archive.writestr(member, p.read_bytes(), compresslevel=3)
        target.replace(args.archive)
        print(json.dumps(stats),args.archive.stat().st_size)


if __name__=="__main__":
    main()
