"""Build the four-scene handoff from the archived ledgers and verified study films."""
import argparse
import csv
import hashlib
from html import escape
import json
import os
from pathlib import Path
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT/"experiments/2026-12-02"
MEDIA = ROOT/"docs/media/astra/study"
NAMES = {"warm_transfer":"단단한 통", "thermal_window":"순간 가열 시험지",
         "dropper":"스포이드", "can_transfer":"얇은 캔"}
PUBLIC = "https://jhyeong687.github.io/so101-sensing-cost/research/"
COLUMNS = ("task", "seed", "condition", "outcome", "reason", "calls", "sensor_requests",
           "invalid_action_calls", "usage_receipts", "input_tokens", "cached_input_tokens",
           "cache_write_input_tokens", "output_tokens", "reasoning_output_tokens", "estimated_usd",
           "estimated_usd_at_uncached_read_rate", "simulation_s", "model_wall_s", "elapsed_s", "film_url")


def read(file):
    return json.loads(file.read_text())


def write_tables(out, ready):
    scope = read(ARCHIVE/"data/presentation-scope.json")
    rows = []
    members = {}
    exposures = []
    notes = [
        "# Sensor Skillbook 발표용 비교 실험", "",
        "네 과제에서 최초 배정한 장면 한 개를 전체 센서(A)와 단계별 선택(C)으로 한 번씩 실행한다. "
        "각 실행은 같은 지시와 초기 상태에서 독립적으로 시작한다. "
        "전체 등록 계획에서 첫 장면만 발표 범위로 정한 시각은 범위 기록에 남겼다.", "",
        "[에피소드별 비교 CSV](comparison.csv) · [모델이 실제로 요청하고 받은 센서](sensor-use.csv)", "",
        "| 과제 | 조건 | 물리 판정 | 모델 호출 | 입력 / 출력 토큰 | 환산 USD | 실제 경과 | 영상 |",
        "|---|---|---|---:|---:|---:|---:|---|"]
    scoped = scope["task_pairs"]
    if set(scoped) != set(NAMES) or scope["episode_limit"] != 8:
        raise ValueError("Expected four matched pairs")
    for task,label in NAMES.items():
        folder = ARCHIVE/"data/agents"/task
        for name in ("transport-plan.json", "transport-calls.csv", "transport-episodes.csv",
                     "paired-results.json", "evidence.zip"):
            if (folder/name).is_file():
                members[f"records/{task}/{name}"] = folder/name
        for proof in folder.glob("call-*-*.json"):
            members[f"records/{task}/{proof.name}"] = proof
        seed = str(scoped[task]["seed"])
        terminal = {}
        if (folder/"transport-episodes.csv").exists():
            with (folder/"transport-episodes.csv").open() as f:
                terminal = {r["condition"]:r for r in csv.DictReader(f) if r["seed"] == seed}
        for arm in ("A","C"):
            case = f"{seed}-{arm}"
            film = MEDIA/task/case
            url = PUBLIC+f"?film=study/{task}/{case}#films"
            data = terminal.get(arm)
            if not data or not (film/"record.json").exists():
                if ready:
                    raise ValueError(f"Missing terminal ledger or verified film for {task}/{case}")
                notes.append(f"| {label} | {arm} | 수집 중 | — | — | — | — | — |")
                continue
            movie = read(film/"record.json")
            endpoint = movie["endpoint"]
            if (endpoint["case"],endpoint["recorded_outcome"],endpoint["recorded_reason"]) != (case,data["outcome"],data["reason"]):
                raise ValueError(f"Different endpoint in ledger and replay: {case}")
            for name, digest in movie["media_sha256"].items():
                if hashlib.sha256((film/name).read_bytes()).hexdigest() != digest:
                    raise ValueError(f"Film integrity error: {case}/{name}")
                members[f"films/{task}/{case}/{name}"] = film/name
            members[f"films/{task}/{case}/record.json"] = film/"record.json"
            elapsed = movie["real_clock"]["duration_s"]
            row = {k:data.get(k,"") for k in COLUMNS}
            row.update(task=task,elapsed_s=round(elapsed,3),film_url=url)
            rows.append(row)
            with (folder/"transport-calls.csv").open() as f:
                calls = [r for r in csv.DictReader(f) if r["case"] == case]
            if len(calls) != int(data["calls"]):
                raise ValueError(f"Different number of prompts and decisions: {case}")
            with ZipFile(folder/"evidence.zip") as archive:
                first = json.loads(archive.read(f"{case}/prompt-001.json"))
            for skill, channels in first["mission"]["commands"]["observations"].items():
                for channel in channels:
                    times = [json.loads(r["fresh_times_s"]).get(channel) for r in calls]
                    exposed = [t for t in times if t is not None]
                    exposures.append(dict(task=task, case=case, condition=arm, channel=channel, skill=skill,
                        explicit_skill_calls=sum(r["action"] == skill for r in calls),
                        prompts_with_latest_slot=len(exposed), distinct_latest_timestamps=len(set(exposed)),
                        prompts_with_raw_history=sum(channel in r["retained"].split() for r in calls)))
            price = f'{float(data["estimated_usd"]):.4f}' if data["estimated_usd"] else "미상"
            tokens = " / ".join(f"{int(data[k]):,}" if data[k] else "미상" for k in ("input_tokens","output_tokens"))
            grade = "성공" if data["outcome"] == "success" else data["outcome"]
            minutes, seconds = divmod(round(elapsed), 60)
            notes.append(f"| {label} | {arm} | {grade} | {data['calls']} | {tokens} | {price} | {minutes}분 {seconds}초 | [재생]({url}) |")
    notes += ["", f"검증된 종료 기록 {len(rows)} / 8회. 과제당 장면이 하나이므로 성공률 보존과 비용 절감률의 일반화는 후속 실험에서 검증한다.", "",
              "A는 매 판단에 RGB 3대, 손목 깊이, 열화상, 소리, 왼손·오른손 촉각을 받는다. C는 동일한 스킬북에서 필요할 때 관측을 요청한다. "
              "모델은 두 조건 모두 다음 스킬과 종료를 직접 결정한다. 같은 이력 보존 규칙을 적용했다.", "",
              "처음에는 두 과제를 병렬 실행했다. 19시 57분부터 최대 네 개의 서로 다른 과제를 동시에 실행했다. 같은 과제의 A·C 순서는 유지했다. 서비스 대기와 캐시 사용량은 실행 시간대와 병렬도에 따라 달라질 수 있다.", "",
              "통계의 단위는 한 에피소드다. 재관측, IK 오류, 잘못된 명령도 합산했다. 입력에는 캐시 읽기, 출력에는 추론 토큰이 포함된다. "
              "구독이 반환한 사용량에 등록한 Standard API 단가를 적용했다. 실제 API 청구액은 수집하지 않았다. "
              "실제 경과는 첫 요청 제출부터 마지막 로컬 처리까지이며, 모델 대기의 합과 물리 시뮬레이션 시간도 CSV에 따로 담았다.", "",
              "센서별 CSV에는 해당 감각 스킬을 직접 요청한 횟수, 최신 관측 칸에 그 센서를 실은 호출 수, 그 안에서 서로 다른 측정 시각 수, 과거 관측 원본을 재전송한 호출 수를 담았다. "
              "feel_contact 한 번으로 양손을 읽으므로 왼손·오른손의 요청 횟수는 중복 합산하지 않는다.", "",
              "공개 페이지의 영상 선택기에서 동작 영상과 실제 대기를 포함한 경과 영상을 전환하고 배속을 바꿀 수 있다. "
              "오프라인 묶음의 index.html에서도 동일한 두 시간축을 제공한다. "
              "각 과제의 evidence.zip에는 입력 JSON, 원본 첨부, 행동, 처리 결과 및 모델 응답 사용량이 있다. "
              "forces.json과 sensors.npz는 해당 행동을 MuJoCo에서 독립 재현한 동기화 표본이다. "
              "순간 가열 과제에서는 12초 이내 처음 34 °C에 도달한 뒤 침지하면 된다. 침지 시점의 온도는 개별 종료 재현 기록에 따로 있다.", "",
              "[연구 페이지]("+PUBLIC+"#results) · [범위 변경 시점](../data/presentation-scope.json) · [실험 원자료](../data/agents/)"]
    out.mkdir(parents=True,exist_ok=True)
    (out/"README.md").write_text("\n".join(notes)+"\n")
    with (out/"comparison.csv").open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=COLUMNS);writer.writeheader();writer.writerows(rows)
    with (out/"sensor-use.csv").open("w",newline="") as f:
        fields = ("task", "case", "condition", "channel", "skill", "explicit_skill_calls", "prompts_with_latest_slot",
                  "distinct_latest_timestamps", "prompts_with_raw_history")
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows(exposures)
    return rows,members


def offline(rows):
    choices = []
    descriptions = []
    for row in rows:
        task,case = row["task"],row["seed"]+"-"+row["condition"]
        choices.append(f'<option value="films/{task}/{case}/">{NAMES[task]} · {case}</option>')
        descriptions.append(f'<tr><td>{NAMES[task]} · {row["condition"]}</td><td>{escape(row["outcome"])}</td><td>{row["calls"]}</td><td>{row["input_tokens"]} / {row["output_tokens"]}</td><td>{row["estimated_usd"] or "미상"}</td></tr>')
    return ("""<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Sensor Skillbook 실험 기록</title>
<style>*{box-sizing:border-box}body{margin:2rem auto;padding:0 1rem;max-width:1100px;background:#111714;color:#ecf1ec;font:16px/1.6 system-ui}a{color:#bcf56c}select{background:#1b241e;color:white;padding:.45rem}video{width:100%;display:block;background:black;margin:1rem 0}table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:.5rem;border-bottom:1px solid #49554c}main{overflow-x:auto}</style>
<h1>Sensor Skillbook</h1><p>A는 전체 센서를 받고, C는 관측 스킬을 고릅니다. 실제 경과 영상에는 응답 대기가 포함됩니다.</p>
<label>과제와 조건 <select id="trial">"""+ "".join(choices)+"""</select></label>
<label>시간축 <select id="clock"><option value="episode.mp4">MuJoCo 동작</option><option value="elapsed.mp4">실제 경과</option></select></label>
<label>배속 <select id="speed"><option>1</option><option>0.5</option><option>2</option><option>4</option><option>8</option><option>16</option></select></label>
<video controls preload="metadata"></video><p><a id="detail">이 영상의 행동·시간표 JSON</a> · <a href="comparison.csv">비교 CSV</a></p>
<main><table><thead><tr><th>과제와 조건</th><th>종료 판정</th><th>호출</th><th>입력 / 출력 토큰</th><th>표준 단가 환산 USD</th></tr></thead><tbody>"""+ "".join(descriptions)+"""</tbody></table></main>
<p>모델은 구독으로 실행했습니다. 실패·재질문도 기록했습니다. 각 과제에서 동일 장면을 한 번씩 비교한 파일럿입니다.</p>
<script>const q=id=>document.querySelector(id),v=q('video');function load(){v.src=q('#trial').value+q('#clock').value;q('#detail').href=q('#trial').value+'record.json'}q('#trial').onchange=q('#clock').onchange=load;q('#speed').onchange=()=>v.playbackRate=Number(q('#speed').value);v.onloadedmetadata=q('#speed').onchange;load()</script></html>""")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,default=ARCHIVE/"presentation")
    parser.add_argument("--zip",type=Path,help="Require all eight episodes and include the full offline evidence")
    args=parser.parse_args()
    rows,members=write_tables(args.out,args.zip is not None)
    if args.zip:
        members.update({"comparison.csv":args.out/"comparison.csv", "sensor-use.csv":args.out/"sensor-use.csv",
                        "data/presentation-scope.json":ARCHIVE/"data/presentation-scope.json"})
        args.zip.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=args.zip.parent) as tempdir:
            temporary = Path(tempdir)/"bundle.zip"
            with ZipFile(temporary,"w",ZIP_DEFLATED,compresslevel=2) as z:
                z.writestr("index.html",offline(rows))
                z.writestr("README.md",(args.out/"README.md").read_text().replace("../data/presentation-scope.json","data/presentation-scope.json").replace("../data/agents/","records/"))
                for name,file in sorted(members.items()):z.write(file,name)
            with ZipFile(temporary) as z:
                if z.testzip():raise ValueError("Damaged package")
            os.replace(temporary,args.zip)
    print(f"Archived {len(rows)} terminal episodes.")
