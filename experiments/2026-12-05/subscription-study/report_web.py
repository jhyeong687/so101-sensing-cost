"""Expose the verified full-task comparison, acoustic outcomes and input calibration beside their replays."""
import json

from analyze import HERE

WEB = HERE.parents[2]/"docs/sensing-feedback"
SOURCE = "https://github.com/jhyeong687/so101-sensing-cost/blob/main/experiments/2026-12-05"


def replace_section(text, name, before, markup):
    start, end = f"<!-- {name} start -->", f"<!-- {name} end -->"
    updated = start+"\n"+markup.strip()+"\n"+end+"\n"
    if start in text:
        a, b = text.split(start)
        _, c = b.split(end+"\n",1)
        return a+updated+c
    if text.count(before) != 1:
        raise ValueError("Missing or repeated insertion point: " + name)
    return text.replace(before,updated+before)


def primary():
    data = json.loads((WEB/"registered-results.json").read_bytes())
    a,c,e = [data["arms"][arm] for arm in "ACE"]
    headings = ("조건","성공 / 배정","모델 호출","별도 센서 요청","성공 1건당 환산액")
    cells = "".join(f"<th scope='col'>{t}</th>" for t in headings)
    channels={(r["arm"],r["group"]):int(r["supplied"]) for r in data["channel_use"]}
    group_labels=(("look_left","왼쪽 RGB"),("look_right","오른쪽 RGB"),("look_wrist","손목 RGB"),
                  ("measure_depth","손목 깊이"),("sense_heat","열화상"),("listen","음향"),("feel_contact","양손 촉각"))
    coverage="".join(f"<tr><th scope='row'>{label}</th>"+"".join(f"<td>{channels[arm,key]}</td>" for arm in "ACE")+"</tr>"
                     for key,label in group_labels)
    body = []
    for arm, label in (("A","전체 센서"),("C","별도 요청"),("E","동작 직후 요청")):
        r=data["arms"][arm]
        rate = f"${r['usd_per_success']:.3f}" if r["usd_per_success"] is not None else "산출 불가"
        body.append(f"<tr><th scope='row'>{arm} · {label}</th><td>{r['success']} / {r['episodes']}</td>"
                    f"<td>{r['total_calls']}</td><td>{r['total_standalone_sensing']}</td><td>{rate}</td></tr>")
    by_task={(r["task"],r["arm"]):r for r in data["by_task"]}
    tasks=(("can_transfer","얇은 캔 이송"),("thermal_window","순간 가열 시험지"),
           ("warm_transfer","단단한 통 이송"),("dropper","스포이드 한 방울"))
    task_rows=[]
    for task,label in tasks:
        cells_by_arm=[]
        for arm in "ACE":
            row=by_task[task,arm]
            cells_by_arm.append(f"<td>{row['completed']} / {row['scenes']} · {float(row['mean_calls']):.1f}회</td>")
        task_rows.append(f"<tr><th scope='row'>{label}</th>{''.join(cells_by_arm)}</tr>")
    bridge = data["cost_components"]
    thermal = data["thermal"]
    hist = data["latencies"]["pilot"]
    today = data["latencies"]["registered"]["all"]
    rejected = data["missing_updates"]["replication"]
    return f"""
<section id="comparison"><div class="sectionhead"><p class="eyebrow">Paired experiment</p><h2>같은 과제를 마치는 데 얼마가 들었을까?</h2></div>
<p class="readable">전체 센서 A는 판단할 때마다 감각을 받는다. C는 센서를 별도로 요청하고, E는 움직임을 지시하면서 동작 직후의 감각도 요청할 수 있다.</p>
<div id="outcome-chart"></div>
<section class="result-block totals-section"><h3 id="comparison-tables">조건별·과제별 수치</h3>
<div class="table-viewport" tabindex="0" role="region" aria-label="공통 장면의 세 조건 비교"><table id="condition-totals"><thead><tr>{cells}</tr></thead><tbody>{''.join(body)}</tbody></table></div>
<div class="table-viewport" tabindex="0" role="region" aria-label="과제별 성공과 평균 호출"><table id="task-totals"><caption>과제별 성공 / 배정 · 한 실행의 평균 호출 수</caption><thead><tr><th scope="col">과제</th><th scope="col">전체 A</th><th scope="col">별도 요청 C</th><th scope="col">동작 직후 E</th></tr></thead><tbody>{''.join(task_rows)}</tbody></table></div>
</section>
<section class="result-block"><h3>같은 장면끼리 비교한 결과와 비용 계산</h3>
<figure class="depth-figure scene-study" id="paired-scenes"><div class="scene-display"><img src="sensing-feedback/registered-comparison.png" alt="동일 장면을 연결한 조건별 호출 수와 토큰 단가 환산액. 실패는 X로 표시함." loading="lazy"></div><figcaption>각 선은 과제와 초기 상태가 같은 한 장면이다. 실패한 실행은 ×로 표시했고, 그때의 호출과 비용도 포함했다. <a href="sensing-feedback/registered-comparison.png">원본 그림</a></figcaption></figure>
<p class="note">금액은 구독에서 확인한 토큰에 당시 API 단가를 적용한 값이다. 응답 전에 연결이 끊긴 {data['routing_incidents']}건은 사용량을 알 수 없다. 영향을 받은 장면 세 조건을 모두 제외하면 {data['clean_scenes']}개 장면의 E−C 성공당 환산액 차이는 {data['clean_delta']:+.3f}달러다.</p>
<p>16개 장면의 E−C 총 환산액 차이를 두 부분으로 나눴다. 호출 횟수 변화에 해당하는 금액은 {bridge['call_count_component_usd']:+.3f}달러, 한 번의 호출에 든 평균 금액 변화는 {bridge['mean_call_price_component_usd']:+.3f}달러였다. 두 값은 성공·실패를 포함한 전체 실행의 차이로 합쳐진다. <a href="{SOURCE}/subscription-study/cost-bridge.csv">장면별 계산</a></p>
</section>
<p>가열된 시험지 {thermal['hot_scenes']}개 장면의 {thermal['hot_trials']}회 실행에서 기존 과제 성공은 {thermal['hot_registered']}회였고, 실제로 뜨거울 때 처음 담그는 조건까지 충족한 실행은 {thermal['hot_strict']}회였다. 기준 미달 장면은 {thermal['cold_dry']}/{thermal['cold_trials']}회에서 마른 상태로 끝났다.</p>
<figure class="matched-film">
  <h3>같은 컵에서 세 로봇은 언제 시험지를 담갔을까?</h3>
  <video controls muted playsinline preload="none" poster="sensing-feedback/overview/thermal-wide.jpg" aria-label="동일한 가열 장면을 전체 센서, 별도 요청, 동작 직후 요청 순으로 비교한 동기화 영상">
    <source media="(max-width: 600px)" src="sensing-feedback/overview/thermal-stacked.mp4" type="video/mp4">
    <source src="sensing-feedback/overview/thermal-wide.mp4" type="video/mp4">
  </video>
  <div class="match-cues" hidden role="group" aria-label="비교 영상에서 사건 시점으로 이동">
    <button type="button" data-sim-time="2.75">34.75 °C 관측 · 2.75초</button>
    <button type="button" data-sim-time="13.75">E의 첫 침지 · 13.75초</button>
  </div>
  <figcaption><span>동일 시드 · MuJoCo 0.25초부터 동시 재생 · 먼저 끝난 실행은 마지막 장면에서 멈춘다.</span><span data-speed-control="동일 장면 세 조건"></span></figcaption>
</figure>
<p>세 방식 모두 2.75초에 34.75 °C를 읽었다. 전체 센서(A)와 별도 요청(C)에서는 시험지가 끝까지 마른 채였다. 동작 직후 요청(E)에서는 13.75초에 처음 담갔고, 그때 물은 26.0 °C였다. 원래 지시는 온도가 기준에 한 번 도달한 뒤 담그는 것이어서 E만 성공했다. 담그는 순간에도 뜨거워야 한다는 별도 기준은 셋 모두 충족하지 못했다. <a href="?case=2026156102-E&amp;call=11#astra-runs">침지 직전 11번째 호출의 열화상 보기</a></p>
<section class="result-block"><h3>동작이 거부됐을 때 센서가 돌아왔을까?</h3><p>처음 네 장면에서 발견한 동작 거부를 다음 열두 장면에서도 확인했다. 이동이나 파지 뒤에 센서를 요청한 명령 {rejected['bundled']}개 가운데 {rejected['lost']}개가 거부되어 새 측정이 돌아오지 않았다. 해당 현상은 {rejected['affected_scenes']}개 장면에서 발생했다.</p>
</section>
<section class="result-block"><h3>모델이 실제로 받은 일곱 입력</h3><p>새 측정이나 이력에 남은 측정이 한 번이라도 실린 호출 수다. 한 호출에 여러 채널이 들어갈 수 있다.</p>
<div class="table-viewport"><table><thead><tr><th>센서</th><th>전체 (A)</th><th>별도 요청 (C)</th><th>동작 직후 (E)</th></tr></thead><tbody>{coverage}</tbody></table></div></section>
<section class="result-block"><h3>이전 실험의 응답 대기는 왜 더 길었을까?</h3>
<figure class="depth-figure"><img src="sensing-feedback/transport-waits.png" loading="lazy" alt="이전 파일럿과 새 실험에서 HTTP 429 기록 유무에 따른 호출별 경과 초. 검은 가로선은 중앙값."><figcaption>이전 112회 중 429가 기록된 {hist['429_marked']['calls']}회는 중앙값 {hist['429_marked']['median_s']:.1f}초, 나머지 {hist['unmarked']['calls']}회는 {hist['unmarked']['median_s']:.1f}초였다. 새 본실험 {today['calls']}회 전체의 중앙값은 {today['median_s']:.1f}초다. 모델 추론, 통신, 재연결이 포함된 클라이언트 측 시간이다.</figcaption></figure></section>
<p class="links"><a href="{SOURCE}/subscription-study/episodes.csv">48회 원장</a><a href="{SOURCE}/subscription-study/channel-use.csv">조건별 센서 전달</a><a href="{SOURCE}/subscription-study/temperature-at-entry.csv">첫 침지 온도</a><a href="{SOURCE}/subscription-study/evidence">모델 입력·응답 원본</a></p></section>
"""


def main():
    path=WEB.parent/"archive.html"
    original=path.read_text()
    html=replace_section(original,"cohort-results",'<section id="reconsider">',primary())
    if 'href="#comparison"' not in html:
        html=html.replace('<a href="#astra-runs">Astra 실행</a>', '<a href="#astra-runs">Astra 실행</a><a href="#comparison">본실험 결과</a>')
    path.write_text(html)


if __name__=="__main__":
    main()
