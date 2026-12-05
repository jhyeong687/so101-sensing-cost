"""Build and score a branch-supported, offline two-call microphone decision probe."""
import argparse
import base64
import csv
import hashlib
import io
import json
import random
import wave
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
AUDIO = HERE.parent / "audio"
INDEX = HERE / "private-index.json"
SCHEDULE_SEED = 761920
GOAL = ("Decide whether to keep holding or release a can during a two-stage proof grip. "
        "Release a can whose shell has permanently yielded, otherwise keep holding. "
        "A release ends the trial. Use the timestamped simulated microphone observations. "
        "Each grayscale spectrogram covers 0.25 s. Time increases left to right; "
        "frequency increases bottom to top from 0 to 24 kHz; intensity spans -100 to 0 dBFS. "
        "Respond with one action.")
SCHEMA = {"type":"object","properties":{"action":{"type":"string","enum":["hold","release"]}},
          "required":["action"],"additionalProperties":False}


def encoded(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()


def digest(obj):
    return hashlib.sha256(encoded(obj)).hexdigest()


def write(path,obj,pretty=True):
    path.parent.mkdir(parents=True,exist_ok=True)
    if pretty:
        path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+"\n")
    else:
        path.write_bytes(encoded(obj))


def load(path):
    return json.loads(path.read_bytes())


def waveform(path):
    with wave.open(str(path)) as f:
        assert (f.getsampwidth(),f.getframerate(),f.getnchannels())==(3,48000,1)
        arr=np.frombuffer(f.readframes(f.getnframes()),np.uint8).reshape(-1,3).astype(np.int32)
    return (((arr[:,0]|arr[:,1]<<8|arr[:,2]<<16)-((arr[:,2]>>7)<<24))/(2**23-1)).astype(np.float32)


def spectrogram(samples):
    frames=np.lib.stride_tricks.sliding_window_view(samples,512)[::128]
    spec=np.abs(np.fft.rfft(frames*np.hanning(512),axis=-1)).T/128
    db=20*np.log10(np.maximum(spec,1e-8))
    pixels=np.uint8(np.clip((db[::-1]+100.)/100.,0.,1.)*255)
    out=io.BytesIO()
    Image.fromarray(pixels).save(out,format="PNG")
    return "data:image/png;base64,"+base64.b64encode(out.getvalue()).decode("ascii")


def observation(pcm,start,gate):
    content=[{"type":"input_text","text":f"Decision time {gate:.2f} s."}]
    for i in range(5):
        t=start+i*.25
        offset=int(t*48000)
        content.extend([{"type":"input_text","text":f"Microphone acquisition {t:.2f}–{t+.25:.2f} s."},
                        {"type":"input_image","detail":"high","image_url":spectrogram(pcm[offset:offset+12000])}])
    return {"role":"user","content":content}


def payload(messages):
    return {"model":"gpt-6.2-astra","instructions":GOAL,"input":messages,
            "text":{"format":{"type":"json_schema","name":"grip_decision","schema":SCHEMA,"strict":True}},
            "max_output_tokens":8192,"reasoning":{"effort":"xhigh"},"store":False,"service_tier":"default"}


def build():
    with (AUDIO/"journal.csv").open() as f:
        rows=[r for r in csv.DictReader(f) if r["mode"]=="fresh" and r["seed"] in ("2026191100","2026191101")
              and r["second_gap_command_mm"]=="22"]
    assert len(rows)==6
    rng=random.Random(SCHEDULE_SEED)
    rng.shuffle(rows)
    schedule=[]
    for i,r in enumerate(rows):
        case=f"s{i+1:02d}"
        name=f"{r['seed']}-{r['stiffness_N_m']}-22.wav"
        pcm=waveform(AUDIO/"wav"/name)
        early=observation(pcm,1,2.25)
        first=payload([early])
        firstfile=f"packets/{case}/first.json"
        write(HERE/firstfile,first,False)
        prior=r["decision1"]
        for arm in (("current","stale") if i%2==0 else ("stale","current")):
            path2=None
            sha2=None
            if prior=="hold":
                late=observation(pcm,2.25 if arm=="current" else 1,3.5)
                second=payload([early,{"role":"assistant","content":'{"action":"hold"}'},late])
                path2=f"packets/{case}/second-{arm}.json"
                write(HERE/path2,second,False)
                sha2=digest(second)
            schedule.append(dict(slot=len(schedule)+1,case=case,arm=arm,source_wav=name,
                                 first_file=firstfile,first_sha256=digest(first),second_file=path2,second_sha256=sha2,
                                 recorded_first=prior,correct_first="release" if int(r["gate1_yielded"]) else "hold",
                                 correct_second="release" if int(r["gate2_yielded"]) else "hold"))
    write(INDEX,dict(purpose="offline counterfactual-free retrospective decision probe",
                     schedule_seed=SCHEDULE_SEED,planned_remote_calls=0,approved_budget_usd=0,
                     independent_layouts=2,worlds=6,schedule=schedule))


def evaluate(index,responses):
    schedule=index["schedule"]
    keyed={(r["slot"],r["stage"]):r for r in responses}
    if len(keyed)!=len(responses):
        raise ValueError("Repeated response for a slot/stage")
    consumed=set()
    results=[]
    next_step=None
    for record in schedule:
        slot=record["slot"]
        row=dict(slot=slot,case=record["case"],arm=record["arm"],status="awaiting_first",
                 queried_first=False,first_correct=None,queried_second=False,second_correct=None,sequence_correct=None)
        for stage in ("first","second"):
            path=record[stage+"_file"]
            reply=keyed.get((slot,stage))
            if not reply:
                if next_step is None:
                    next_step=(record,stage)
                break
            req=load(HERE/path)
            if not digest(req)==record[stage+"_sha256"]==reply.get("request_sha256"):
                raise ValueError("Wrong wire payload for response")
            data=reply["response"]
            if set(data)!={"action"} or data["action"] not in ("hold","release"):
                raise ValueError("Unexpected action response")
            action=data["action"]
            consumed.add((slot,stage))
            correct=action==record["correct_"+stage]
            row.update({"queried_"+stage:True,stage+"_correct":correct})
            if stage=="first":
                if action=="release":
                    row.update(status="ended_at_first_release",sequence_correct=correct)
                    break
                if record["recorded_first"]!="hold":
                    row.update(status="first_hold_off_recorded_branch",sequence_correct=False)
                    break
                row.update(status="awaiting_second")
            else:
                row.update(status="ended_at_second",sequence_correct=row["first_correct"] and correct)
        results.append(row)
    if consumed!=set(keyed):
        raise ValueError("Unknown slot, unrequested stage or response after release")
    finished=[r for r in results if r["sequence_correct"] is not None]
    paired=[]
    for case in dict.fromkeys(r["case"] for r in results):
        arms={r["arm"]:r["sequence_correct"] for r in results if r["case"]==case}
        if all(isinstance(v,bool) for v in arms.values()):
            paired.append(dict(case=case,current=arms["current"],stale=arms["stale"],
                               current_minus_stale=int(arms["current"])-int(arms["stale"])))
    return dict(purpose="Decision sequence only; no new physics rollouts or provider invoices",
                slots=len(results),responses=len(consumed),finished=len(finished),
                sequence_accuracy=sum(r["sequence_correct"] for r in finished)/len(finished) if finished else None,
                off_recorded_branch=sum(r["status"]=="first_hold_off_recorded_branch" for r in results),
                by_arm={arm:{"complete":sum(r["arm"]==arm for r in finished),
                             "correct":sum(r["arm"]==arm and r["sequence_correct"] for r in finished)} for arm in ("current","stale")},
                complete_pairs=len(paired),paired=paired,actual_billed_usd=None,results=results),next_step


def mock(req):
    # Deterministic previously calibrated rule. The mock has access only to the transmitted packet.
    peaks=[]
    freq=np.fft.rfftfreq(512,1/48000)
    for part in req["input"][-1]["content"]:
        if part["type"]=="input_image":
            raw=base64.b64decode(part["image_url"].split(",",1)[1],validate=True)
            with Image.open(io.BytesIO(raw)) as img: pix=np.asarray(img)[::-1]
            peaks.append(min(int(pix[abs(freq-f)<=150,:].max())*100/255-100 for f in (1410,2670)))
    assert len(peaks)==5
    return {"action":"release" if max(peaks)>=-37.450980392156865 else "hold"}


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command",choices=("build","next","grade","mock"))
    ap.add_argument("--responses",type=Path,help="JSON list of slot, stage, request_sha256, response objects")
    args=ap.parse_args()
    if args.command=="build":
        build()
        return
    index=load(INDEX)
    log=load(args.responses) if args.responses else []
    if args.command=="mock":
        if args.responses: ap.error("Mock starts a separate scripted log")
        while True:
            result,step=evaluate(index,log)
            if step is None: break
            record,stage=step
            packet=load(HERE/record[stage+"_file"])
            log.append(dict(slot=record["slot"],stage=stage,request_sha256=digest(packet),response=mock(packet)))
        write(HERE/"mock-responses.json",log)
        write(HERE/"mock-summary.json",dict(type="decoder-only local round trip",external_calls=0,**result))
        return
    result,step=evaluate(index,log)
    if args.command=="next" and step is not None:
        record,stage=step
        # stdout is the exact portable payload. Evaluation-only slot and stage stay on stderr.
        import sys
        print(f"slot={record['slot']} stage={stage} request_sha256={record[stage+'_sha256']}",file=sys.stderr)
        sys.stdout.buffer.write((HERE/record[stage+"_file"]).read_bytes())
    else:
        print(json.dumps(result,indent=2))


if __name__=="__main__":
    main()
