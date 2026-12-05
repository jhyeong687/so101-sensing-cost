"""Render the registered results directly from the checked scene and call ledgers."""
import csv
import json

from analyze import HERE
from cost_bridge import save_bridge

PAPER = HERE.parent/"paper"
WEB = HERE.parents[2]/"docs/sensing-feedback"


def load(name):
    return json.loads((HERE/name).read_bytes())


def rows(name):
    with (HERE/name).open() as file:
        return list(csv.DictReader(file))


def report():
    report = load("results.json")
    arms = report["conditions"]
    if report["terminal"] != 48 or any(arms[k]["episodes"] != 16 for k in "ACE"):
        raise ValueError("Incomplete matched cohort")
    incidence = load("rejections.json")
    sensitivity = load("sensitivity.json")
    balanced = load("task-balance.json")
    temperature = rows("temperature-at-entry.csv")
    channel_use = rows("channel-use.csv")
    hot = [r for r in temperature if r["true_first_crossing_s"]]
    cold = [r for r in temperature if not r["true_first_crossing_s"]]
    wet = [float(r["temperature_at_first_wet_C"]) for r in hot if r["temperature_at_first_wet_C"]]
    c, e = arms["C"], arms["E"]
    triplets = balanced["paired_success"]["E-C"]
    paired = [r for r in rows("matched-effects.csv") if r["comparison"] == "E-C"]
    less = sum(float(r["calls_difference"]) < 0 for r in paired)
    same = sum(float(r["calls_difference"]) == 0 for r in paired)
    # Approximate costs are attached to recorded native usage; early transport failures lack receipts.
    body = [
        r"\begin{table}[!t]\centering\caption{Registered full-task executions on 16 common scenes. Standalone counts only separate sensing commands. Costs use observed token receipts and the historical rate card.}",
        r"\small\setlength{\tabcolsep}{4pt}\begin{tabular}{@{}lrrr@{}}\toprule",
        r" & A: full & C: separate & E: endpoint\\\midrule",
    ]
    measures = [("Passed (of 16)", "success", "d"), ("Total decisions","total_calls","d"),
                ("Standalone sensing","total_standalone_sensing","d"), ("Mean decisions","mean_calls",".2f"),
                (r"USD per assigned run","mean_usd",".3f"), (r"USD per success","usd_per_success",".3f")]
    for title, field, spec in measures:
        body.append(title + " & " + " & ".join(format(arms[k][field],spec) if arms[k][field] is not None
                                                  else "---" for k in "ACE")+r"\\")
    body += [r"\bottomrule\end{tabular}\label{tab:registered}\end{table}", "",
             f"On the 16 matched scenes, E used fewer decisions than C on {less}, the same number on {same}, "
             f"and more on {16-less-same}. Both passed {triplets['both']} scenes. E alone passed "
             f"{triplets['endpoint_only']}, C alone passed {triplets['reference_only']}, and both failed {triplets['neither']}.",
             r"Figure~\ref{fig:registered} shows every trajectory, including unsuccessful runs.",
             r"\begin{figure*}[!t]\centering\includegraphics[width=.94\textwidth]{registered-comparison}",
             r"\caption{One line per simulation scene, with the same layout and goal across A, C and E. Each point is one full trajectory. Color identifies the task.}\label{fig:registered}\end{figure*}"]
    delta = e["usd_per_success"] - c["usd_per_success"]
    clean = sensitivity["estimates"]["estimated_usd"]["clean_triplets"]["E_minus_C"]
    low, high = sensitivity["estimates"]["estimated_usd"]["delete_one_scene_E_minus_C_range"]
    uncached = sensitivity["estimates"]["estimated_usd_at_uncached_read_rate"]["all_receipted_episode_calls"]["E_minus_C"]
    def signed(value):
        return f"{value:+.3f}"
    body.append("")
    body.append(
        f"The E-minus-C difference in receipt-based dollars per success was {signed(delta)}. "
        f"{len(report['routing_failures'])} routing failures returned no action or usage receipt. "
        f"We archived the failed attempts, retained all earlier receipted decisions, and verified the retried request hashes. Removing every affected scene "
        f"left {sensitivity['clean_scenes']} complete triplets and a difference of {signed(clean)} USD. "
        f"Across single-scene omissions the difference ranged from {signed(low)} to {signed(high)} USD. "
        f"Pricing cache reads at the uncached rate gave {signed(uncached)} USD.")
    bridge = save_bridge()["E-C"]
    body.append("")
    cohort = rows("episodes.csv")
    costs_per_call = {a:sum(float(r["estimated_usd"]) for r in cohort if r["condition"]==a)
                         /arms[a]["total_calls"] for a in "CE"}
    cache_percent = {a:100*sum(int(r["cached_input_tokens"]) for r in cohort if r["condition"]==a)
                        /arms[a]["input"] for a in "CE"}
    body.append(
        f"Returning selected sensors at a motion endpoint changed both the number and composition of requests. "
        f"The mean receipted cost per call was {costs_per_call['C']:.4f} USD in C and {costs_per_call['E']:.4f} "
        f"USD in E. Output tokens per decision averaged {c['output']/c['total_calls']:.0f} and "
        f"{e['output']/e['total_calls']:.0f}, while {cache_percent['C']:.1f} and {cache_percent['E']:.1f} percent "
        f"of input tokens were reported as cache reads. These observed differences, including service-side cache "
        f"reuse, are part of the measured cost under each interface.")
    body.append("")
    body.append(
        f"A descriptive accounting check decomposes each scene's change in episode cost into the change in call "
        f"count valued at the two arms' average price per call, and the change in mean price valued at their average count. "
        f"Summed over the sixteen assigned scenes, the two E-minus-C components are {signed(bridge['call_count_component_usd'])} "
        f"and {signed(bridge['mean_call_price_component_usd'])} USD, respectively. Their sum is the difference in total "
        f"receipted costs across assignments. The decomposition does not identify a causal price for a particular sensor.")
    a = incidence["discovery"]
    b = incidence["replication"]
    body.append("")
    body.append(
        f"In the four discovery scenes, inverse-kinematics or action rejection left "
        f"{a['lost']}/{a['bundled']} bundled commands without a requested sensor update. Across the twelve subsequent "
        f"scenes this recurred on {b['lost']}/{b['bundled']} bundled commands in {b['affected_scenes']}/12 scenes. "
        "An error leaves the arm stationary. The existing history and the controller's error feedback remain available. "
        "A subsequent sensing command can acquire a new sample.")
    sent = {(r["arm"],r["group"]):r for r in channel_use}
    def visible(arm, skill):
        r = sent[arm,skill]
        return int(r["supplied"])
    body.append("")
    body.append(
        f"Across C's {c['total_calls']} decisions, wrist depth appeared in {visible('C','measure_depth')} inputs, "
        f"audio in {visible('C','listen')}, bilateral touch in {visible('C','feel_contact')} and thermal imagery "
        f"in {visible('C','sense_heat')}. Across E's {e['total_calls']} decisions the corresponding counts were "
        f"{visible('E','measure_depth')}, {visible('E','listen')}, {visible('E','feel_contact')} and {visible('E','sense_heat')}. "
        "These counts include retransmission through history and may overlap across channels.")
    stats = dict(hot_trials=len(hot),hot_scenes=len({r['seed'] for r in hot}),cold_trials=len(cold),
                 hot_registered=sum(r["registered_success"]=="True" for r in hot),
                 hot_strict=sum(r["stricter_success"]=="True" for r in hot),
                 cold_dry=sum(r["correct_dry"]=="True" for r in cold),wet_trials=len(wet),
                 wet_C_range=[min(wet),max(wet)] if wet else [])
    body.append("")
    body.append(
        f"Of {len(hot)} strip trajectories on {stats['hot_scenes']} heated scenes, "
        f"{stats['hot_registered']} met the assigned crossing criterion and {stats['hot_strict']} also met the hot-entry "
        f"criterion. In subthreshold scenes {stats['cold_dry']}/{len(cold)} trajectories correctly stayed dry. "
        "These scores use the same recorded motions with a different physical endpoint.")
    body.append("")
    example, = [r for r in temperature if r["seed"]=="2026156102" and r["arm"]=="E"]
    if (example["entry_call"], example["latest_supplied_roi_C"], example["latest_supplied_thermal_s"],
            example["supplied_thermal_origin"]) != ("11","25.6","12.0","history"):
        raise ValueError("First-entry example differs from its archived request")
    body.append("In the first assigned early-hot scene, all three interfaces returned the same 34.75-degree cup reading "
                "at 2.75 s. A and C finished without any liquid contact. E immersed the strip for 1.544 s, starting "
                "at 13.750 s when the liquid had cooled to 26.0 degrees. The request for the movement that entered the "
                "liquid (call 11) included a more recent 25.6-degree reading from 12.00 s in its history. The assigned "
                "instruction explicitly allowed immersion after any prior crossing. This behavior satisfied that "
                "instruction and failed the separate hot-entry criterion; it does not establish that E missed the cooling.")
    (PAPER/"registered-results.tex").write_text("\n".join(body)+"\n")
    abstract = (
        "A remote manipulation policy can reduce the input to one decision by choosing which sensors to read. "
        "What does that choice cost over a completed task? We compare three observation interfaces on a simulated "
        "SO-ARM101 with seven sensor groups. Across 16 matched scenes spanning four tasks, a single model received "
        "all sensors (A), requested sensors in separate decisions (C), or could also request selected readings at "
        "the endpoint of a movement (E). Each interface ran from the same initial state and was graded on the physical outcome. "
        f"A, C and E completed {arms['A']['success']}, {c['success']} and {e['success']} of 16 assignments in "
        f"{arms['A']['total_calls']}, {c['total_calls']} and {e['total_calls']} decisions, respectively. "
        f"Applying a common tariff to reported tokens and including failed trajectories gave "
        f"USD {arms['A']['usd_per_success']:.2f}, {c['usd_per_success']:.2f} and {e['usd_per_success']:.2f} per success. "
        f"Endpoint requests returned no measurement on {b['lost']} of {b['bundled']} bundled commands in the twelve "
        f"scenes following discovery of this failure mode. On heated test-strip scenes, {stats['hot_registered']} of "
        f"{stats['hot_trials']} trajectories satisfied the assigned threshold-crossing task and {stats['hot_strict']} "
        "also satisfied a separate hot-entry criterion. Request archives and synchronized replays link these outcomes "
        "to the exact images, forces and sample times available at each decision."
    )
    (PAPER/"cohort-abstract.tex").write_text(abstract+"\n")
    public = dict(assigned=48,scenes=16,arms=arms,matched_success=triplets,latencies=report["latencies"],
                  clean_scenes=sensitivity["clean_scenes"],routing_incidents=len(report["routing_failures"]),
                  cost_delta=delta,clean_delta=clean,missing_updates=incidence,thermal=stats,
                  cost_components=bridge,by_task=rows("by-task.csv"),channel_use=channel_use,model="gpt-6.2-astra",
                  costs="Historical rate equivalents on recorded subscription usage")
    (WEB/"registered-results.json").write_text(json.dumps(public,ensure_ascii=False,indent=2,allow_nan=False)+"\n")


if __name__=="__main__":
    report()
