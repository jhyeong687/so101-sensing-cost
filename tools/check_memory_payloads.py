"""Replay the same submitted request with different raw-sensor retention rules."""
import argparse
import csv
import json
from pathlib import Path
from audit_astra_packets import local_raw
from run_astra_study import prompt_payload


def measure(folder):
    manifest=json.loads((folder/"manifest.json").read_text())
    for case in sorted(folder.glob("*-?")):
        if not (case/"attempts.jsonl").exists():continue
        reads=lambda file:[json.loads(l) for l in file.read_text().splitlines()]
        history=[]
        current=local_raw(json.loads((case/"initial-observation.json").read_text()),case)
        turns=reads(case/"turns.jsonl") if (case/"turns.jsonl").exists() else []
        for attempt in reads(case/"attempts.jsonl"):
            i=attempt["index"]
            saved=json.loads((case/f"prompt-{i:03d}.json").read_text())
            retained=history[-manifest["history_turns"]:]
            for policy in ("replay","last_seen","latest"):
                text,paths=prompt_payload(saved["mission"],retained,current,history_media=policy,sparse_touch=True)
                packet=json.loads(text)
                if policy==manifest["history_media"]:assert saved==packet
                total_png=sum(path.stat().st_size for path in paths)
                histories=[s for turn in packet["earlier_public_turns"] for s in turn["observation"].get("sensors",{}).values()]
                yield dict(task=manifest["task"],case=case.name,call=i,retention=policy,attachments=len(paths),
                           attachment_file_bytes=total_png,json_utf8_bytes=len(text.encode()),
                           historical_full_sensor_samples=sum(any(k in s for k in ("attachment","xyz_N","nonzero_index_Fx_Fy_Fz_N")) for s in histories))
            if i<=len(turns):
                turn=turns[i-1]
                if not turn["result"].get("infrastructure_retry"):
                    history.append({"observation":current,"action":turn.get("action")})
                    current=local_raw(turn["result"],case)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("runs",type=Path,nargs="+");p.add_argument("--out",type=Path,required=True)
    a=p.parse_args(); rows=[row for folder in a.runs for row in measure(folder.resolve())]
    with a.out.open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
