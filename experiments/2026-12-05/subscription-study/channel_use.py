"""Trace each requested channel to returned measurements and subsequent model inputs."""
import argparse
import json
from collections import Counter,defaultdict

from analyze import CURRENT, HERE, lines, registration, write_csv
from run_astra_study import OBSERVATIONS

RAW = {"attachment","nonzero_index_Fx_Fy_Fz_N","xyz_N"}


def analyze_channels():
    rows = []
    for item in registration():
        case = item["seed"]+"-"+item["arm"]
        folder = CURRENT/item["task"]/case
        if not (folder/"result.json").is_file():
            continue
        seen=set()
        for turn in lines(folder/"turns.jsonl"):
            idx = turn["index"]
            packet=json.loads((folder/f"prompt-{idx:03d}.json").read_bytes())
            latest=packet["latest_observation"].get("sensors",{})
            history=[r["observation"].get("sensors",{}) for r in packet["earlier_public_turns"]]
            result=turn["result"].get("sensors",{})
            choice=turn.get("action") or {}
            for skill,channels in OBSERVATIONS.items():
                new,repeat,prior=set(),set(),set()
                for channel in channels:
                    if channel in latest and RAW.intersection(latest[channel]):
                        entry=(channel,latest[channel]["t_s"])
                        (repeat if entry in seen else new).add(entry)
                        seen.add(entry)
                    for obs in history:
                        if channel in obs and RAW.intersection(obs[channel]):
                            prior.add((channel,obs[channel]["t_s"]))
                rows.append(dict(task=item["task"],seed=item["seed"],arm=item["arm"],call=idx,group=skill,
                                 separate_request=int(choice.get("skill")==skill),
                                 endpoint_request=int(skill in (choice.get("observe_after") or [])),
                                 returned=int(any(ch in result for ch in channels)),
                                 new_input=int(bool(new)),repeat_input=int(bool(repeat)),history_input=int(bool(prior)),
                                 supplied=int(bool(prior or new or repeat))))
    return rows


def sum_by_group(rows):
    groups=defaultdict(Counter)
    for r in rows:
        g=groups[(r["arm"],r["group"])]
        for key in ("separate_request","endpoint_request","returned","new_input","repeat_input","history_input","supplied"):
            g[key]+=r[key]
        g["calls"]+=1
    return [dict(arm=arm,group=s,**counts) for (arm,s),counts in sorted(groups.items())]


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save",action="store_true")
    args=parser.parse_args()
    rows=analyze_channels()
    totals=sum_by_group(rows)
    print([(r["arm"],r["group"],r["separate_request"],r["endpoint_request"]) for r in totals])
    if args.save:
        if len({(r["seed"],r["arm"]) for r in rows})!=48: raise SystemExit("Incomplete cohort")
        write_csv(HERE/"channel-use.csv",totals)
        write_csv(HERE/"channel-use-per-turn.csv",rows)
