"""Check the complete matched ledger and prepare paper and web figures. Requires matplotlib."""
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
LABELS = {"local_trigger": "Local trigger", "remote_latched": "Latched reading", "remote_recheck": "Freshness guard"}


def count(rows, key):
    return sum(int(r[key]) for r in rows)


def load(folder):
    rows = [json.loads(line) for line in (folder / "trials.jsonl").read_text().splitlines()]
    with (folder / "assignments.csv").open() as f:
        plan = list(csv.DictReader(f))
    assert len(rows) == len(plan) == 108
    for r, p in zip(rows, plan):
        assert (r["id"], r["seed"], r["profile"], r["policy"], r["injected_delay_s"]) == (
            int(p["id"]), int(p["seed"]), p["profile"], p["policy"], float(p["injected_delay_s"]))
        assert r["hot_entry"] + r["cold_entry"] <= 1
        assert (r["first_wet_s"] is None) == (r["entry_C"] is None)
        assert r["success"] == (r["legacy_event_success"] and (
            r["first_wet_s"] is None if r["true_crossing_s"] is None else r["hot_entry"]))
        if r["success"] and r["hot_entry"]:
            assert r["entry_C"] >= 34 and r["first_wet_s"] <= 12 and r["longest_consecutive_dip_s"] >= .5 - 1e-9
    seeds = defaultdict(list)
    for r in rows:
        seeds[r["seed"]].append(r)
    assert len(seeds) == 12
    for group in seeds.values():
        assert len(group) == 9
        for field in ("staged_state_sha256", "ready_s", "pulse_center_s", "pulse_peak_C", "event_found",
                      "event_or_deadline_sample_s", "apparent_C", "thermal_frames_checked"):
            assert len({r[field] for r in group}) == 1, field
        for field in ("first_wet_s", "entry_C", "success"):
            assert len({r[field] for r in group if r["injected_delay_s"] == 0}) == 1
    return rows, seeds


def summary(group):
    hot = [r for r in group if r["true_crossing_s"] is not None]
    cool = [r for r in group if r["true_crossing_s"] is None]
    return {"scenes": len(group), "hot_scenes": len(hot), "below_threshold_scenes": len(cool),
            "hot_scenes_completed": count(hot, "success"), "below_threshold_correctly_dry": count(cool, "success"),
            "cold_entries": count(group, "cold_entry"), "successes": count(group, "success"),
            "legacy_successes": count(group, "legacy_event_success"),
            "no_trigger": sum(r["controller_action"] == "no_trigger" for r in group),
            "guard_vetoes": sum(r["controller_action"] == "fresh_guard_veto" for r in group),
            "deadline_ended": sum(r["controller_action"] == "deadline_before_command" for r in group)}


def save_csv(path, rows):
    with path.open("w", newline="") as out:
        w = csv.DictWriter(out, fieldnames=rows[0], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def figure(folder, groups):
    colors = {"local_trigger": "#16653d", "remote_latched": "#ad4f00", "remote_recheck": "#00699a"}
    delays = sorted({d for p, d in groups})
    fig, axes = plt.subplots(1, 2, figsize=(7.5, 2.85), sharex=True)
    for ax, metric, title in zip(axes, ("hot_scenes_completed", "cold_entries"),
                                 ("Heated scenes completed", "Entries below 34 °C")):
        ref = groups["local_trigger", 0][metric]
        ax.axhline(ref, lw=1.5, color=colors["local_trigger"], ls=(0, (3, 2)), label="Local trigger (one reference)")
        for policy, marker in (("remote_latched", "s"), ("remote_recheck", "o")):
            # Slight horizontal dodge to expose agreement; nominal delays are the labeled categories.
            x = [i + (-.045 if marker == "s" else .045) for i in range(len(delays))]
            y = [groups[policy, d][metric] for d in delays]
            ax.plot(x, y, color=colors[policy], label=LABELS[policy], marker=marker, ls="none", ms=5,
                    markerfacecolor="white" if marker == "o" else colors[policy])
        ax.set_title(title, fontsize=11, loc="left")
        denominator = 6 if metric == "hot_scenes_completed" else 12
        ax.set_ylim(-.5, denominator+.6)
        ax.set_yticks(range(0, denominator+1, 2))
        ax.set_xticks(range(4), ["0", "0.5", "2", f"{delays[-1]:.2f}"])
        ax.set_xlabel("Delay setting (s)", fontsize=9)
        ax.grid(axis="y", color="#dee3e0", linewidth=.6)
        ax.spines[["right", "top"]].set_visible(False)
        ax.tick_params(labelsize=8)
    axes[0].set_ylabel("Scenes (out of 6 heated)", fontsize=9)
    axes[1].set_ylabel("Scenes (out of 12 total)", fontsize=9)
    fig.legend(*axes[0].get_legend_handles_labels(), loc="upper center", frameon=False,
               ncol=3, fontsize=8, bbox_to_anchor=(.5, 1))
    fig.tight_layout(rect=(0, 0, 1, .89))
    fig.savefig(folder / "hot-entry.pdf", bbox_inches="tight")
    svg = folder / "hot-entry.svg"
    fig.savefig(svg, bbox_inches="tight")
    svg.write_text("\n".join(line.rstrip() for line in svg.read_text().splitlines()) + "\n")
    plt.close(fig)


def main():
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    rows, seeds = load(folder)
    keys = sorted({(r["policy"], r["injected_delay_s"]) for r in rows})
    tables = {}
    paired = []
    by_profile = []
    for policy, delay in keys:
        group = [r for r in rows if (r["policy"], r["injected_delay_s"]) == (policy, delay)]
        tables[policy, delay] = summary(group)
        for profile in sorted({r["profile"] for r in group}):
            by_profile.append({"policy": policy, "delay_s": delay, "profile": profile,
                               **summary([r for r in group if r["profile"] == profile])})
        discordance = Counter()
        for r in group:
            local = next(s for s in seeds[r["seed"]] if s["policy"] == "local_trigger")
            discordance[(r["success"], local["success"])] += 1
        paired.append({"policy": policy, "delay_s": delay, "both_pass": discordance[True, True],
                       "both_fail": discordance[False, False], "only_local_passes": discordance[False, True],
                       "only_delayed_passes": discordance[True, False]})
    save_csv(folder / "counts.csv", [{"policy": k[0], "delay_s": k[1], **v} for k, v in tables.items()])
    save_csv(folder / "counts-by-profile.csv", by_profile)
    save_csv(folder / "paired.csv", paired)
    figure(folder, tables)
    print(json.dumps({"verified_rollouts": len(rows), "verified_matched_scenes": len(seeds),
                      "unique_physical_delays_s": sorted({r["injected_delay_s"] for r in rows}),
                      "staging_s": median(r["ready_s"] for r in rows)}))


if __name__ == "__main__":
    main()
