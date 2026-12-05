"""Report sensitivity of the receipt-subtotal cost per success to scenes and cache pricing."""
import json
import argparse

from analyze import HERE, analyze


def ratio(rows, arm, cost):
    group=[r for r in rows if r["condition"]==arm]
    n=sum(r["outcome"]=="success" for r in group)
    return sum(r[cost] for r in group)/n if n and all(r[cost] is not None for r in group) else None


def sensitivity(rows,summary):
    scenes={r["seed"] for r in rows}
    impacted={int(r["case"].split("-")[0]) for r in summary["pre_action_routing_failures"]}
    clean=[r for r in rows if r["seed"] not in impacted]
    output={}
    for field in ("estimated_usd","estimated_usd_at_uncached_read_rate"):
        def describe(group):
            costs={a:ratio(group,a,field) for a in "ACE"}
            return {**costs,"E_minus_C":costs["E"]-costs["C"] if None not in [costs["E"],costs["C"]] else None}
        omissions=[describe([r for r in rows if r["seed"]!=seed])["E_minus_C"] for seed in scenes]
        output[field]={"all_receipted_episode_calls":describe(rows),"clean_triplets":describe(clean),
                       "delete_one_scene_E_minus_C_range":([min(omissions),max(omissions)] if None not in omissions else None)}
    return dict(scenes=len(scenes),clean_scenes=len(scenes-impacted),interrupted_seeds=sorted(impacted), estimates=output)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--save",action="store_true")
    args=parser.parse_args()
    rows,_,_,summary=analyze()
    # Keep only matched triplets in an in-progress diagnostic.
    complete={r["seed"] for r in rows if sum(x["seed"]==r["seed"] for x in rows)==3}
    out=sensitivity([r for r in rows if r["seed"] in complete],summary)
    print(json.dumps(out,indent=2))
    if args.save:
        if summary["terminal"]!=48:raise SystemExit("Incomplete cohort")
        (HERE/"sensitivity.json").write_text(json.dumps(out,indent=2,allow_nan=False)+"\n")
