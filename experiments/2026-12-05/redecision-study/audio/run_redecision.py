"""Two-decision physical proof test. --commission uses a separate layout."""
import argparse
import csv
import hashlib
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path

import mujoco as mj
import numpy as np

HERE = Path(__file__).resolve().parent
STUDY = HERE.parent.parent
sys.path.insert(0,str(STUDY / "audio-action-study"))
import run as first

STIFFNESSES = (350,800,6000)
LOADS = (26,22)
SEEDS = tuple(range(2026191100,2026191104))
MODES = ("fresh","lock_first","stale","other_layout")
DT = .0005
G1, VERIFY, G2, END = 4500,5080,7000,8300
FIRST_START = 2000
RATE = 48000
THRESH = first.RULE["threshold_dBFS"]


def save_csv(name, rows):
    with (HERE/name).open("w",newline="") as file:
        writer = csv.DictWriter(file,rows[0],lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def wav_path(seed, stiffness, load):
    return HERE / "wav" / f"{seed}-{stiffness}-{load}.wav"


def score(wave):
    # Left zero-padding contributes four feature-floor windows, allowing the previously
    # frozen 9-window decoder to be reused on the two equal 5-window observations.
    assert wave.size == 60_000
    quantized = np.rint(np.clip(wave,-1,1)*(2**23-1))/(2**23-1)
    return first.acoustic_evidence(np.pad(quantized,(48_000,0)))


def measure(model,data,shell):
    force = np.maximum(0,first.read_taxels(model,data)[:,:,2]).sum(axis=1)
    return dict(gap_mm=float(82.414-1000*sum(data.qpos[5:7])),left_N=float(force[0]),right_N=float(force[1]),
                yielded=int(shell.count[0]),residual_mm=float(1000*max(model.qpos_spring[shell.addresses[0]])))


def physical_pass(ground,state):
    if ground:
        return bool(state["gap_mm"]>=50 and max(state["left_N"],state["right_N"])<.05)
    return bool(not state["yielded"] and min(state["left_N"],state["right_N"])>.10)


def simulate(job, frame_callback=None, decide_release=None, *, export_microphone=None):
    seed, stiffness, load, mode, donor = job
    m,d = first.reset(first.EpisodeKey(seed,"thermal_only","open","can"))
    m.opt.timestep=DT
    shell=first.CanShell(m)
    m.jnt_stiffness[shell.springs[0]]=stiffness
    xy=d.body("canister_1").xpos[:2].copy()
    hi=first.solve_ik(m,d,[*xy,.075],-15)
    low=first.solve_ik(m,d,[*xy,.022],-9)
    d.qpos[:5]=hi
    d.ctrl[:5]=hi
    first.set_jaw_gap(m,d,65)
    d.qpos[5:7]=d.ctrl[5:7]
    mj.mj_forward(m,d)
    noise=int(np.random.SeedSequence([seed,787]).generate_state(1)[0])
    mic=first.AudioMic(m,noise)
    waveform=np.empty((END,mic.count),np.float32)
    event_times=[]
    release1,release2=False,False
    read2=None
    score2=None
    for i in range(END+1):
        t=i*DT
        if i==G1:
            raw1=waveform[FIRST_START:G1].ravel()
            score1=score(raw1)
            release1=(score1>=THRESH if decide_release is None
                      else decide_release(raw1.copy(), FIRST_START*DT, G1*DT))
            physics1=measure(m,d,shell)
        if i==VERIFY:
            after1=measure(m,d,shell)
        if i==G2:
            raw2=waveform[G1:G2].ravel()
            coherent_score2=score(raw2)
            physics2=measure(m,d,shell)
            state_hash=first.digest(np.r_[d.qpos,d.qvel,m.qpos_spring[shell.addresses[0]]])
            if not release1 and mode!="lock_first":
                if mode=="stale":
                    read2=raw1
                elif mode=="other_layout":
                    read2=first.donor_pcm(wav_path(*donor))[int(G1*DT*RATE):int(G2*DT*RATE)]
                else:
                    read2=raw2
                score2=score(read2)
            if read2 is not None and decide_release is not None:
                acquired = FIRST_START*DT if mode=="stale" else G1*DT
                release2=decide_release(read2.copy(), acquired, G2*DT)
            else:
                release2=release1 or (score2 is not None and score2>=THRESH)
        if frame_callback is not None and i%40==0:
            frame_callback(m,d,i,release1,release2)
        if i==END:
            break
        a=first.smoothstep((t-.15)/.7)
        d.ctrl[:5]=(1-a)*hi+a*low
        gap=65-(65-26)*first.smoothstep((t-1.05)/.8)
        if i>=G1 and release1:
            gap=26+(65-26)*first.smoothstep((t-2.25)/.24)
        elif t>=2.55:
            gap=26+(load-26)*first.smoothstep((t-2.55)/.45)
            if i>=G2 and release2:
                gap=load+(65-load)*first.smoothstep((t-3.50)/.32)
        first.set_jaw_gap(m,d,gap)
        mj.mj_step(m,d)
        mj.mj_forward(m,d)
        if abs(d.time-(i+1)*DT)>1e-8 or not np.isfinite(d.qpos).all():
            raise ValueError("Unstable physical trajectory")
        hits=shell.update(d)
        if hits:
            event_times.append(round((i+1)*DT,5))
        waveform[i]=mic.sample_step(d,hits)
    final=measure(m,d,shell)
    if export_microphone is not None:
        first.write_pcm24(export_microphone, waveform.ravel())
    if mode=="prerecord":
        first.write_pcm24(wav_path(seed,stiffness,load),waveform.ravel())
    ground1=bool(physics1["yielded"])
    ground2=bool(physics2["yielded"])
    eligible=not release1 and not ground1 and physical_pass(ground1,after1)
    return dict(seed=seed,stiffness_N_m=stiffness,second_gap_command_mm=load,mode=mode,
                donor_seed=donor[0] if donor else None,donor_stiffness=donor[1] if donor else None,
                first_score_dBFS=score1,coherent_second_dBFS=coherent_score2,policy_second_dBFS=score2,
                decision1="release" if release1 else "hold",decision2="release" if release2 else "hold",
                gate1_yielded=physics1["yielded"],gate2_yielded=physics2["yielded"],
                first_decision_correct=int(release1==ground1), first_physically_correct=int(physical_pass(ground1,after1)),
                initially_correct_hold=int(eligible),late_physical_yield=int(not ground1 and ground2),
                missed_switch=int(eligible and ground2 and not release2),
                false_switch=int(eligible and not ground2 and release2),correct_switch=int(eligible and ground2 and release2),
                final_pass=int(physical_pass(ground2,final)),**{"first_check_"+k:v for k,v in after1.items()},
                **{"final_"+k:v for k,v in final.items()},physical_events_s="|".join(map(str,event_times)),
                gate2_state_sha256=state_hash,original_mic_through_gate2_sha256=first.digest(waveform[:G2]))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commission",action="store_true")
    args=parser.parse_args()
    if args.commission:
        rows=[simulate((2026191000,k,g,"commission",None)) for k,g in product(STIFFNESSES,LOADS)]
        save_csv("commission.csv",rows)
        print([(r["stiffness_N_m"],r["second_gap_command_mm"],r["gate1_yielded"],r["gate2_yielded"],r["decision1"],r["decision2"],r["final_pass"]) for r in rows])
        return
    (HERE/"wav").mkdir(exist_ok=True)
    worlds=list(product(SEEDS,STIFFNESSES,LOADS))
    with ProcessPoolExecutor(2) as workers:
        pre=list(workers.map(simulate,[(s,k,g,"prerecord",None) for s,k,g in worlds]))
        jobs=[]
        for s,k,g in worlds:
            donor=(SEEDS[(SEEDS.index(s)+1)%len(SEEDS)],STIFFNESSES[(STIFFNESSES.index(k)+1)%len(STIFFNESSES)],g)
            jobs.extend((s,k,g,mode,donor if mode=="other_layout" else None) for mode in MODES)
        rows=list(workers.map(simulate,jobs))
    for i,baseline in enumerate(pre):
        assert all(all(r[k]==baseline[k] for k in ("gate2_state_sha256","original_mic_through_gate2_sha256",
                      "gate1_yielded","gate2_yielded","decision1","first_physically_correct")) for r in rows[i*4:i*4+4])
    save_csv("journal.csv",rows)
    scores=[]
    for mode in MODES:
        group=[r for r in rows if r["mode"]==mode]
        eligible=[r for r in group if r["initially_correct_hold"]]
        scores.append(dict(mode=mode,worlds=len(group),first_decision_correct=sum(r["first_decision_correct"] for r in group),
                           first_physically_correct=sum(r["first_physically_correct"] for r in group),
                           initially_correct_hold=len(eligible),late_yield_among_these=sum(r["late_physical_yield"] for r in eligible),
                           stable_intact_among_these=sum(not r["late_physical_yield"] for r in eligible),
                           correctly_switched=sum(r["correct_switch"] for r in group),missed_switches=sum(r["missed_switch"] for r in group),
                           false_switches=sum(r["false_switch"] for r in group),physical_pass=sum(r["final_pass"] for r in group)))
    save_csv("scores.csv",scores)
    files=[HERE/"protocol.md",HERE/"run_redecision.py",STUDY/"audio-action-study/run.py",
           STUDY/"encoding-study/posthoc-frequency/audit.json",*(first.ROOT/"environment"/k for k in ("sensors.py","can_shell.py","can_scene.xml","pilot.py","kinematics.py"))]
    (HERE/"audit.json").write_text(json.dumps(dict(new_layouts=list(SEEDS),commission_layout=2026191000,stiffness=STIFFNESSES,
          proof_loads_mm=LOADS,remote_calls=0,learned_model_calls=0,worlds=len(worlds),control_rollouts=len(rows),
          prerecordings=len(pre),gate1_s=2.25,gate2_s=3.50,final_s=4.15,aligned_physics_and_sound_before_second_action=True,
          input_sha256={str(p.relative_to(first.ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
          waveform_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((HERE/"wav").glob("*.wav"))},
          threshold_dBFS=THRESH,mujoco=mj.__version__),indent=2)+"\n")
    print(scores)


if __name__=="__main__":
    main()
