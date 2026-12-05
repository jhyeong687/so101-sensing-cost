"""Secondary wrong-recording manipulation. Keep the prespecified 96 rows unchanged."""
from concurrent.futures import ProcessPoolExecutor
import csv
import hashlib
import json

import run_redecision as study
from verify import scores, physically_ok

if __name__=="__main__":
    cases=[]
    for i,seed in enumerate(study.SEEDS):
        for k,other in ((800,6000),(6000,800)):
            cases.append((seed,k,22,"other_layout",(study.SEEDS[(i+1)%len(study.SEEDS)],other,22)))
    with ProcessPoolExecutor(2) as pool:
        rows=list(pool.map(study.simulate,cases))
    with (study.HERE/"journal.csv").open() as f:
        previous={(int(r["seed"]),int(r["stiffness_N_m"]),int(r["second_gap_command_mm"])):r for r in csv.DictReader(f) if r["mode"]=="fresh"}
    for r,job in zip(rows,cases):
        ref=previous[job[:3]]
        assert r["gate2_state_sha256"]==ref["gate2_state_sha256"] and r["first_physically_correct"]==1 and r["initially_correct_hold"]
        donor=study.wav_path(*job[4])
        recovered=scores(donor)[1]
        assert abs(recovered-r["policy_second_dBFS"])<1e-8 and (r["decision2"]=="release")==(recovered>=study.THRESH)
        assert r["final_pass"]==physically_ok(r["gate2_yielded"],r["final_gap_mm"],r["final_left_N"],r["final_right_N"],r["final_yielded"])
    study.save_csv("posthoc-donor-journal.csv",rows)
    metrics=dict(type="post_hoc_targeted_audio_swap",source_worlds=len(rows),new_layouts=0,
                 late_yield=sum(r["late_physical_yield"] for r in rows),stable_intact=sum(not r["late_physical_yield"] for r in rows),
                 missed_switches=sum(r["missed_switch"] for r in rows),false_switches=sum(r["false_switch"] for r in rows),
                 coherent_pass=sum(int(previous[j[:3]]["final_pass"]) for j in cases),swap_physical_pass=sum(r["final_pass"] for r in rows),
                 reconstructed_donor_scores=True,physical_prefixes_matched=True,external_calls=0,
                 protocol_sha256=hashlib.sha256((study.HERE/"posthoc-donor.md").read_bytes()).hexdigest())
    (study.HERE/"posthoc-donor.json").write_text(json.dumps(metrics,indent=2)+"\n")
    print(metrics)
