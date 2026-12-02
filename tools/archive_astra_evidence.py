"""Create a portable, checksummed evidence snapshot without local account paths."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import zipfile

from audit_astra_packets import audit


def portable(value):
    if isinstance(value,list):
        return [portable(item) for item in value]
    if isinstance(value,dict):
        return {k:("observations/"+Path(v).name if k=="image" else portable(v)) for k,v in value.items()}
    return value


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
        schema_files = set(manifest.get("response_schema_files", {"all": "schema.json"}).values())
        if not schema_files.issubset(path.name for path in folder.glob("schema*.json")):
            raise ValueError("A registered response schema is missing from the run directory")
        for name in ("manifest.json", "instructions.txt", *sorted(schema_files)):
            save(Path(name),(folder/name).read_bytes())
        for case in sorted(folder.glob("*-?")):
            requests=case/"attempts.jsonl"
            if not requests.exists(): continue
            captured=requests.read_bytes().splitlines()
            finished=(case/"turns.jsonl").read_bytes().splitlines()[:len(captured)] if (case/"turns.jsonl").exists() else []
            batch=[("initial-observation.json",json.dumps(portable(json.loads((case/"initial-observation.json").read_text())),ensure_ascii=False).encode())]
            batch.append(("attempts.jsonl", b"\n".join(captured)+b"\n"))
            if finished:
                batch.append(("turns.jsonl", b"\n".join(json.dumps(portable(json.loads(line)),ensure_ascii=False).encode() for line in finished)+b"\n"))
            grading=case/"result.json"
            if grading.exists() and json.loads(grading.read_text())["calls"]==len(finished):
                batch.append(("result.json",grading.read_bytes()))
            for attempt in map(json.loads,captured):
                filename=f"prompt-{attempt['index']:03d}.json"
                batch.append((filename,(case/filename).read_bytes()))
            for name,content in batch:
                save(Path(case.name)/name,content)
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
