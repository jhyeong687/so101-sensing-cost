"""Describe how call counts and observed mean call prices sum to a paired cost difference."""
import json
from collections import Counter, defaultdict
from decimal import Decimal

from analyze import CURRENT, HERE, lines, registration, write_csv
from run_astra_study import OBSERVATIONS
from summarize_astra_study import per_call

KINDS=("standalone_sense","accepted_motion","rejected_motion","terminal","other")


def count(case):
    turns = lines(case/"turns.jsonl")
    classes = Counter()
    total = Decimal(0)
    for turn in turns:
        skill = (turn.get("action") or {}).get("skill")
        if skill in OBSERVATIONS:
            kind = "standalone_sense"
        elif skill in {"move","set_grip"}:
            kind = "rejected_motion" if turn["result"].get("error") else "accepted_motion"
        elif skill in {"finish","give_up"}:
            kind = "terminal"
        else:
            kind = "other"
        classes[kind] += 1
        charge = per_call(turn.get("usage"))
        if charge is None:
            raise ValueError("An episode turn is missing usage: " + case.name)
        total += charge
    return len(turns), total, classes


def analyze_bridge():
    scenes = defaultdict(dict)
    for row in registration():
        case = CURRENT/row["task"]/(row["seed"]+"-"+row["arm"])
        if not (case/"result.json").exists():
            continue
        scenes[(row["task"],row["seed"])][row["arm"]] = count(case)
    contrasts = []
    for (task,seed),arms in scenes.items():
        for ref in ("C","A"):
            if not {"E",ref}.issubset(arms):
                continue
            ne,te,ce = arms["E"]
            nb,tb,cb = arms[ref]
            re,rb = te/ne,tb/nb
            counts = (ne-nb)*(re+rb)/2
            prices = (re-rb)*(ne+nb)/2
            if abs(counts+prices-(te-tb)) > Decimal("1E-20"):
                raise ValueError("Cost decomposition mismatch")
            contrasts.append(dict(task=task,seed=seed,contrast="E-"+ref,delta_calls=ne-nb,
                **{k:ce[k]-cb[k] for k in KINDS},delta_receipted_usd=te-tb,
                call_count_component_usd=counts,mean_call_price_component_usd=prices))
    return contrasts


def save_bridge():
    values=analyze_bridge()
    if len(values)!=32:
        raise SystemExit("Await all sixteen scene triplets")
    write_csv(HERE/"cost-bridge.csv",values)
    result={}
    for contrast in ("E-C","E-A"):
        group=[r for r in values if r["contrast"]==contrast]
        result[contrast]={k:float(sum(r[k] for r in group)) for k in
                          ("delta_receipted_usd","call_count_component_usd","mean_call_price_component_usd")}
        result[contrast].update({k:sum(r[k] for r in group) for k in ("delta_calls",*KINDS)})
    (HERE/"cost-bridge.json").write_text(json.dumps(result,indent=2)+"\n")
    return result


if __name__ == "__main__":
    save_bridge()
