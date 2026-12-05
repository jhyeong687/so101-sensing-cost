"""Write the supplementary comparisons from all physical outcomes and token receipts."""
import csv
import json
from collections import Counter

from analyze import HERE
from report_web import SOURCE, WEB, replace_section

GROUPS = {"rgb_left":"왼쪽 RGB", "rgb_right":"오른쪽 RGB", "wrist_rgb":"손목 RGB",
          "depth":"손목 깊이", "thermal":"열화상", "audio":"음향", "tactile":"양측 촉각"}
ENGLISH = {"rgb_left":"left RGB", "rgb_right":"right RGB", "wrist_rgb":"wrist RGB",
           "depth":"wrist depth", "thermal":"thermal", "audio":"audio", "tactile":"bilateral touch"}


def read_csv(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def acoustic_results():
    rows=read_csv(HERE/"acoustic-actions.csv")
    pairs={}
    for row in rows:
        pairs.setdefault((row["seed"],row["stiffness_N_m"]),{})[row["mode"]]=row
    stats={}
    for mode in ("fresh","stale"):
        group=[v[mode] for v in pairs.values()]
        stats[mode]={k:sum(int(r[k]) for r in group) for k in ("initially_correct_hold","correct_switch",
                     "missed_switch","false_switch","first_decision_correct","first_physically_correct","final_pass")}
        stats[mode]["both_gates_pass"]=sum(int(r["first_physically_correct"]) and int(r["final_pass"]) for r in group)
    both=Counter((v["fresh"]["final_pass"],v["stale"]["final_pass"]) for v in pairs.values())
    stats["fresh_only"]=both["1","0"]
    stats["stale_only"]=both["0","1"]
    stats["model_calls"]=len(read_csv(HERE/"acoustic-calls.csv"))
    stats["second_calls_per_branch"]=sum(v["fresh"]["decision1"]=="hold" for v in pairs.values())
    if len(pairs)!=6 or stats["model_calls"]!=6+2*stats["second_calls_per_branch"]:
        raise ValueError("Acoustic branch or call count mismatch")
    return stats


def main():
    audio=acoustic_results()
    shots=json.loads((WEB/"acoustic-runs/index.json").read_bytes())
    if len(shots)!=6:raise ValueError("Replays are incomplete")
    source=HERE.parent/"input-study"
    calibration={r["variant"]:r for r in read_csv(source/"subscription-marginals.csv")}
    cal_csv=read_csv(source/"subscription-receipts.csv")
    local={r["group"]:float(r["packet_ms"]) for r in read_csv(source/"local-packet-medians.csv") if r["pose"]=="initial"}
    winner=max(float(calibration[k]["delta_input_tokens_median"]) for k in GROUPS)
    leaders=[k for k in GROUPS if float(calibration[k]["delta_input_tokens_median"])==winner]
    touch=calibration["tactile"]
    recovery=read_csv(HERE/"recovery-actions.csv")
    pairs={}
    for row in recovery:
        if row["status"]=="executed":
            pairs.setdefault(row["case"],{})[row["mode"]]=row
    valid=len(pairs)
    active=sum(g["stationary"]["physical_progress"]=="True" for g in pairs.values())
    base=sum(g["as_recorded"]["physical_progress"]=="True" for g in pairs.values())
    if len({r["case"] for r in recovery})!=8 or len(cal_csv)!=121:
        raise ValueError("Incomplete supplementary assignments")

    published = dict(usage=read_csv(HERE/"study-usage.csv"), acoustic=audio, recovery=dict(assigned_scenes=8,eligible_scenes=valid,
                     stationary_progress=active,control_progress=base), calibration=calibration)
    (WEB/"supplementary-results.json").write_text(json.dumps(published,ensure_ascii=False,indent=2)+"\n")
    fresh,old=audio["fresh"],audio["stale"]
    second=audio["second_calls_per_branch"]
    different=[s for s in shots if s["outcomes"]["fresh"]["final_pass"] != s["outcomes"]["stale"]["final_pass"]]
    featured=different[0] if different else shots[0]
    example_en=""
    if different:
        f,h=(featured["outcomes"][k] for k in ("fresh","stale"))
        example_en=(f" In the first discordant scene (seed {f['seed']}, stiffness {f['stiffness_N_m']} N/m), "
                    f"the second choices were {f['decision2']} with the updated observation and {h['decision2']} with "
                    f"the reused one. The resulting left/right pad loads were {f['final_left_N']:.2f}/{f['final_right_N']:.2f} N "
                    f"and {h['final_left_N']:.2f}/{h['final_right_N']:.2f} N, respectively.")
    tex = [
      r"\subsection{Model decisions on six acoustic worlds}",
      f"Two new layouts crossed with three shell stiffnesses gave six physical scenes. At 2.25 s the model saw five quarter-second spectrograms and chose hold or release. An initial release ended both decision sequences. In {second}/6 scenes the model held and reached a second choice at 3.50 s. Both branches saw the same first grip and history. One received current sound; the other received the earlier windows with their true capture times. All {audio['model_calls']} returned model actions were executed. The graded final state was correct in {fresh['final_pass']}/6 updated and {old['final_pass']}/6 reused-sound branches. Only the updated branch passed in {audio['fresh_only']} scenes; only the reused branch passed in {audio['stale_only']}. The first physical check passed in {fresh['first_physically_correct']}/6 scenes. This small test conditions the second decision on the first action. Each eligible branch sampled one new model response. Replication would be needed to separate a change due to the sound from variation across responses. The synthetic sound and the underlying shell event share a generator.",
      r"\subsection{Returning a sensor after a rejected movement}",
      f"Before the eight later can and strip scenes started, we registered a one-step intervention after the first infeasible movement requesting an endpoint observation. {valid}/8 scenes qualified. We reconstructed each state twice, preserving the error, pose feedback, prior actions and prior measurements. The control replayed the exact next request. The other branch added the requested sensors sampled while stationary. We resampled one decision in both branches and executed it. A movement or gripper adjustment produced at least 1 mm of physical progress in {active}/{valid} stationary-sensor branches and {base}/{valid} controls." if valid else
      "None of the eight later scenes had a qualifying rejection followed by another decision. The planned intervention therefore yielded no model comparison.",
      r"\subsection{Marginal input size at fixed task context}",
      f"We checked all 121 acknowledgements against their matched task, state and history, including each native image digest. Among the seven groups the largest median input increment over an empty observation was {winner:g} tokens ({', '.join(ENGLISH[k] for k in leaders)}). The bilateral tactile increment ranged from {float(touch['delta_input_tokens_min']):g} to {float(touch['delta_input_tokens_max']):g} tokens across eleven contexts. This contrast includes channel metadata and uses the study's sparse three-axis encoding. Time differences include routing and response variation. Per-group differences need not sum to the all-sensor difference."
    ]
    tex[1]+=example_en
    tex.append(f"We also profiled native packet preparation at a stationary initial pose and a loaded pose on the collector Mac. "
               f"Each of nine variants was measured twelve times per pose after warm-up. At the initial pose the median was "
               f"{local['rgb_left']:.1f} ms for left RGB, {local['thermal']:.2f} ms for buffered thermal, "
               f"{local['audio']:.2f} ms for buffered sound and {local['tactile']:.2f} ms for touch. RGB and depth share "
               f"a camera-render pass. These collector timings exclude earlier sensor acquisition and remote inference.")
    (HERE.parent/"paper/supplementary-results.tex").write_text("\n\n".join(tex)+"\n")
    trows="".join(f"<tr><th scope='row'>{name}</th><td>{float(calibration[k]['delta_input_tokens_median']):,.0f}</td>"
        f"<td>{float(calibration[k]['delta_input_tokens_min']):,.0f} ~ {float(calibration[k]['delta_input_tokens_max']):,.0f}</td>"
        f"<td>{float(calibration[k]['wall_s_median']):.2f}초</td><td>${float(calibration[k]['estimated_usd_median']):.4f}</td></tr>" for k,name in GROUPS.items())
    cost_html=f"""
<section id="sensor-cost"><div class="sectionhead"><p class="eyebrow">121 matched requests</p><h2>같은 판단에 센서 하나를 더하면?</h2></div>
<p class="readable">같은 상태와 이력을 담은 11개 요청에서 입력만 바꾸고, 모델이 동일한 형식으로 수신 확인을 보내게 했다. 센서가 비어 있는 요청과 비교하면 {', '.join(GROUPS[k] for k in leaders)}의 입력 증가량 중앙값이 {winner:,.0f}토큰으로 가장 컸다.</p>
<figure class="depth-figure"><img src="sensor-token-cost.png" alt="일곱 센서에서 파지 전·하중 정점·해제 뒤 입력의 실제 토큰 증가량" loading="lazy"><figcaption>점 하나는 해당 센서를 넣은 요청과 같은 맥락의 빈 요청 사이 입력 토큰 차이다.</figcaption></figure>
<div class="table-viewport" tabindex="0" role="region" aria-label="센서별 측정 결과"><table><thead><tr><th>센서</th><th>증가 토큰 중앙값</th><th>증가 토큰 범위</th><th>호출 전체 대기 중앙값</th><th>호출 전체 환산액 중앙값</th></tr></thead><tbody>{trows}</tbody></table></div>
<p>시뮬레이터 안에서 멈춘 팔의 센서 자료를 준비하는 데 걸린 시간도 따로 쟀다. 첫 자세에서 왼쪽 RGB는 중앙값 {local['rgb_left']:.1f} ms, 이미 측정된 열화상은 {local['thermal']:.2f} ms, 저장된 음향을 스펙트로그램으로 만드는 데는 {local['audio']:.2f} ms가 걸렸다. RGB와 깊이는 같은 카메라 렌더링을 공유한다. <a href="{SOURCE}/input-study/local-packet-timing.csv">두 자세의 로컬 측정 216건</a></p>
<p class="note">대기와 환산액에는 공통 지시와 응답이 포함된다. 실험 원장에는 빈 요청, 각 손 단독, 일곱 센서 전체와 비교한 값도 있다. <a href="{SOURCE}/input-study/subscription-receipts.csv">호출 121건</a> · <a href="{SOURCE}/input-study/subscription-marginals.csv">짝지은 차이</a> · <a href="{SOURCE}/subscription-study/study-usage.csv">실험별 전체 호출·토큰·환산액</a></p></section>"""
    opts="".join(f"<option value='{s['scene']}'{' selected' if s['scene']==featured['scene'] else ''}>{s['seed']} · 외피 강성 {s['stiffness_N_m']} N/m</option>" for s in shots)
    prefix="acoustic-runs/"+featured["scene"]+"/"
    notes = []
    for shot in shots:
        f, h = (shot["outcomes"][k] for k in ("fresh", "stale"))
        decision = {"hold": "계속 쥠", "release": "놓음"}
        if f["decision1"] == "release":
            description = "첫 판단에서 캔을 놓아 두 실행이 함께 끝났다."
        else:
            description = (f"새 소리로 재판단한 결과는 ‘{decision[f['decision2']]}’, "
                           f"처음 소리로 재판단한 결과는 ‘{decision[h['decision2']]}’이었다.")
        loads = (f" 양쪽 패드의 최종 하중은 각각 {f['final_left_N']:.2f}·{f['final_right_N']:.2f} N과 "
                 f"{h['final_left_N']:.2f}·{h['final_right_N']:.2f} N이었다.")
        hidden = "" if shot["scene"] == featured["scene"] else " hidden"
        notes.append(f"<p data-acoustic-scene='{shot['scene']}'{hidden}>{description}{loads}</p>")
    acoustic_html=f"""
<section id="model-audio"><div class="sectionhead"><p class="eyebrow">Astra / Acoustic decisions</p><h2>같은 캔을 잡은 뒤 다시 들려줬을 때</h2></div>
<p class="readable">Astra가 2.25초에 소리를 보고 놓거나 쥐기로 결정했다. 처음부터 놓은 캔은 그 시점에 판단이 끝난다. 계속 쥔 {second}개 장면에서는 3.50초에 새 소리 또는 첫 소리를 주고 실제로 동작시켰다. 최종 물리 판정은 새 소리 {fresh['final_pass']}/6, 처음 소리 {old['final_pass']}/6이었다. 같은 입력에서도 응답이 달라질 수 있고, 여기서는 조건별로 한 번씩 판단했다.</p>
<label for="acoustic-case">캔 장면</label> <select id="acoustic-case">{opts}</select><div aria-live="polite">{''.join(notes)}</div>
<figure class="sensor-film"><video controls playsinline preload="metadata" id="acoustic-model-film" poster="{prefix}poster.webp" src="{prefix}replay.mp4"></video><figcaption>왼쪽은 새 소리, 오른쪽은 처음 소리를 다시 받은 실행이다. 영상의 소리는 왼쪽 장면의 모의 마이크 신호다. <span data-speed-control="Astra 파지 재판단"></span></figcaption></figure><p><a href="{SOURCE}/subscription-study/acoustic-actions.csv">12회 물리 판정</a> · <a href="{SOURCE}/subscription-study/acoustic-calls.csv">모델 결정 {audio['model_calls']}건</a></p></section>"""
    recovery_html=(f"<p>이후 여덟 장면 중 {valid}개에서 거부 직후의 상태를 복원할 수 있었다. 원래 피드백으로 다시 판단했을 때 팔이나 턱이 1 mm 이상 움직인 경우는 {base}/{valid}회였고, 멈춰 있는 동안 요청한 센서까지 돌려줬을 때는 {active}/{valid}회였다. 한 번의 다음 명령만 평가했다. <a href='{SOURCE}/subscription-study/recovery-actions.csv'>복원 장면과 다음 동작</a></p>"
                  if valid else "<p>이후 여덟 장면에서 사전에 정한 이동 거부 조건에 해당하는 사례는 없었다.</p>")
    page=WEB/"index.html"
    html=replace_section(page.read_text(),"model-audio",'<section id="audio-study">',acoustic_html)
    html=replace_section(html,"sensor-cost",'<section id="inputs">',cost_html)
    html=replace_section(html,"stationary-result",'<details class="sensor-table"><summary>이전 실험의 응답 대기는 왜 더 길었을까?',recovery_html)
    html=html.replace('<a href="#inputs">일곱 입력</a>', '<a href="#sensor-cost">센서별 토큰</a>').replace('<a href="#audio-study">음향 실험</a>', '<a href="#model-audio">음향 재판단</a>')
    if 'src="acoustic-runs.js"' not in html:
        html=html.replace("</body>",'<script src="acoustic-runs.js"></script>\n</body>')
    page.write_text(html)


if __name__=="__main__":
    main()
