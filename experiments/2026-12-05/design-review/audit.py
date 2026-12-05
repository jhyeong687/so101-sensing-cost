"""Verify the final deck's displayed slide order, the historical comparison, and the prospective assignments."""
import argparse
import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ARCHIVE = HERE.parents[1] / "2026-12-02" / "data" / "agents"
EXPECTED_DECK = "b62b28763de71fcb1dcd3bb77630f87faeeef6a53b74e78b7cf5f14e406e4aec"
SLIDES = {3: "RunPod", 10: "MLX90640", 13: "성공 판정", 19: "첫 침지",
          20: "로컬 감시", 21: "요청한 센서", 22: "스포이드", 23: "환산비", 24: "추가 호출",
          26: "집계 범위", 27: "재첨부", 28: "모델 대기", 29: "관측을 함께 반환",
          30: "걸쇠", 31: "실물 검증"}


def table(path):
    with path.open(newline="", encoding="utf-8-sig") as source:
        return list(csv.DictReader(source))


def deck_index(deck):
    fingerprint = hashlib.sha256(deck.read_bytes()).hexdigest()
    if fingerprint != EXPECTED_DECK:
        raise ValueError("The source file differs from the reviewed final deck")
    with ZipFile(deck) as z:
        rel = {v.get("Id"): v.get("Target") for v in ElementTree.fromstring(z.read("ppt/_rels/presentation.xml.rels"))}
        slides = ElementTree.fromstring(z.read("ppt/presentation.xml")).find("{*}sldIdLst")
        locators = []
        for number, slide in enumerate(slides, 1):
            if number not in SLIDES:
                continue
            target = rel[slide.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")]
            part = ElementTree.fromstring(z.read("ppt/" + target))
            words = " ".join("".join(n.itertext()) for n in part.findall(".//{http://schemas.openxmlformats.org/drawingml/2006/main}t"))
            assert SLIDES[number] in words, (number, SLIDES[number])
            locators.append({"page": number, "locator": SLIDES[number], "pptx_part": target})
    return {"sha256": fingerprint, "slide_count": len(slides), "verified_displayed_pages": locators}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("final_pptx", type=Path)
    args = p.parse_args()
    deck = deck_index(args.final_pptx)
    episodes = []
    for path in sorted(ARCHIVE.glob("*/transport-episodes.csv")):
        for row in table(path):
            episodes.append((path.parent.name, row))
    checks = {}
    for arm in "AC":
        rows = [row for _, row in episodes if row["condition"] == arm]
        checks[arm] = {"n": len(rows), "success": sum(r["outcome"] == "success" for r in rows),
                       "calls": sum(int(r["calls"]) for r in rows),
                       "estimated_usd": str(sum(Decimal(r["estimated_usd"]) for r in rows)),
                       "provider_usage_records": sum(int(r["usage_receipts"]) for r in rows)}
    assert checks["A"]["calls"] == 41 and checks["C"]["calls"] == 71
    assert all(r["n"] == r["success"] == 4 and r["calls"] == r["provider_usage_records"] for r in checks.values())
    classes = defaultdict(list)
    for row in table(HERE.parent / "assignments.csv"):
        classes[(row["task"], row["seed"], row["fixture"])].append(row["arm"])
    assert len(classes) == 16 and all(sorted(arms) == list("ACE") for arms in classes.values())
    coverage = defaultdict(Counter)
    for task, _, fixture in classes:
        coverage[task][fixture] += 1
    calibration = {"paired_scenes": 16,
                   "upper_95_if_zero_E_only_failures": round(1 - .05 ** (1/16), 6),
                   "independent_scenes_needed_if_zero_for_bound_below_10pct": math.ceil(math.log(.05)/math.log(.90))}
    result = {"input_presentation": deck, "historical_logged_pairs": checks, "registered_scene_counts": coverage,
              "planning_only": calibration}
    (HERE / "source-audit.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(f"{deck['slide_count']} slides; {len(episodes)} historical episodes; {len(classes)} prospective scenes")


if __name__ == "__main__":
    main()
