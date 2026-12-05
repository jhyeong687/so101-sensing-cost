"""Reconstruct all branch choices from PCM24 WAV files and physical grades from the journal."""
import csv
import hashlib
import json
import wave
from collections import Counter
from pathlib import Path

import numpy as np

HERE=Path(__file__).resolve().parent


def scores(path):
    with wave.open(str(path)) as f:
        assert (f.getnframes(),f.getframerate(),f.getsampwidth(),f.getnchannels())==(199200,48000,3,1)
        b=np.frombuffer(f.readframes(f.getnframes()),np.uint8).reshape(-1,3).astype(np.int32)
    mono=(((b[:,0]|b[:,1]<<8|b[:,2]<<16)-((b[:,2]>>7)<<24))/(2**23-1)).astype(np.float32)
    freq=np.fft.rfftfreq(512,1/48000)
    out=[]
    for start in (48000,108000):
        blocks=mono[start:start+60000].reshape(5,12000)
        spectral=[]
        for blk in blocks:
            windows=np.lib.stride_tricks.sliding_window_view(blk,512)[::128]
            amps=np.abs(np.fft.rfft(np.hanning(512)*windows,axis=-1))/128
            db=20*np.log10(np.maximum(amps,1e-8))
            q=np.uint8(np.clip(1+db/100,0,1)*255)
            lower=min(q[:,abs(freq-center)<=150].max() for center in (1410,2670))
            spectral.append(int(lower)*100/255-100)
        out.append(max(spectral))
    return out


def physically_ok(damaged,gap,left,right,final_events):
    if damaged: return gap>=50 and max(left,right)<.05
    return final_events==0 and min(left,right)>.10


def main():
    with (HERE/"journal.csv").open() as f: rows=list(csv.DictReader(f))
    archive=json.loads((HERE/"audit.json").read_bytes())
    estimates={}
    for name, sha in archive["waveform_sha256"].items():
        path=HERE/"wav"/name
        assert hashlib.sha256(path.read_bytes()).hexdigest()==sha
        estimates[path.stem]=scores(path)
    transitions=Counter()
    for r in rows:
        fixture=r["seed"]+"-"+r["stiffness_N_m"]+"-"+r["second_gap_command_mm"]
        early,late=estimates[fixture]
        assert abs(early-float(r["first_score_dBFS"]))<1e-9 and abs(late-float(r["coherent_second_dBFS"]))<1e-9
        threshold=archive["threshold_dBFS"]
        first=early>=threshold
        second=first
        if not first and r["mode"]!="lock_first":
            evidence=late
            if r["mode"]=="stale": evidence=early
            if r["mode"]=="other_layout":
                donor=r["donor_seed"]+"-"+r["donor_stiffness"]+"-"+r["second_gap_command_mm"]
                assert donor!=fixture and r["donor_seed"]!=r["seed"]
                evidence=estimates[donor][1]
            assert abs(evidence-float(r["policy_second_dBFS"]))<1e-9
            second=evidence>=threshold
        assert (first,second)==(r["decision1"]=="release",r["decision2"]=="release")
        events=[float(v) for v in r["physical_events_s"].split("|") if v]
        ground1,ground2=(any(v<=t for v in events) for t in (2.25,3.50))
        assert ground1==bool(int(r["gate1_yielded"])) and ground2==bool(int(r["gate2_yielded"]))
        final=physically_ok(ground2,*[float(r["final_"+k]) for k in ("gap_mm","left_N","right_N","yielded")])
        assert final==bool(int(r["final_pass"]))
        init=physically_ok(ground1,*[float(r["first_check_"+k]) for k in ("gap_mm","left_N","right_N","yielded")])
        assert init==bool(int(r["first_physically_correct"]))
        if r["mode"]=="fresh": transitions[f"{int(ground1)}_to_{int(ground2)}"]+=1
    assert len(rows)==96 and len(estimates)==24
    out=dict(journal_rows_independently_rechecked=len(rows),native_wav_files=len(estimates),ground_truth_by_world=transitions,
             actions_from_recorded_pcm=True,first_and_last_physical_checks=True)
    (HERE/"validation.json").write_text(json.dumps(out,indent=2)+"\n")
    print(out)


if __name__=="__main__": main()
