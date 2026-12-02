"use strict";
(async () => {
  const field = id => document.getElementById(id);
  const names = {warm_transfer:"단단한 통 이송", thermal_window:"가열 시험지", dropper:"스포이드 분주", can_transfer:"얇은 캔 이송"};
  const grade = arm => arm.terminal ? (arm.wins ? "성공" : arm.infra ? "실행 중단" : "실패") : "미종료";
  const completeCost = arm => arm.terminal === 1 && arm.complete_prices === 1 && Number.isFinite(arm.mean_usd);
  const dollars = value => "$" + value.toFixed(3);
  const delta = new Intl.NumberFormat("ko-KR", {style:"percent", signDisplay:"exceptZero", maximumFractionDigits:1});
  try {
    const response = await fetch("data/agent-study.json");
    if (!response.ok) throw Error("data");
    const records = Object.values(await response.json());
    const sum = metric => records.reduce((n,r) => n+r[metric],0);
    for (const row of records) {
      const tr = field("paper-conditions").insertRow();
      const {A, C} = row.conditions;
      const ratio = row.matched.ratio_of_total_costs_on_receipt_complete_pairs_only;
      const cells = [names[row.task], grade(A), grade(C),
        completeCost(A) ? dollars(A.mean_usd) : "—", completeCost(C) ? dollars(C.mean_usd) : "—",
        Number.isFinite(ratio) ? delta.format(ratio - 1) : "—"];
      for (const value of cells) tr.insertCell().textContent = value;
      const usage = tr.insertCell();
      if (row.attempted) {
        const link=document.createElement("a");
        link.href="https://github.com/jhyeong687/so101-sensing-cost/blob/main/experiments/2026-12-02/data/agents/"+row.task+"/transport-calls.csv";
        link.textContent = row.received+" / "+row.attempted;
        usage.append(link);
      } else usage.textContent="0 / 0";
    }
    const cases=new Map();
    for(const task of records)for(const call of task.wait_ledger||[]){
      if(!cases.has(call.case))cases.set(call.case,{label:names[task.task]+" · "+call.case,rows:[]});
      cases.get(call.case).rows.push(call);
    }
    const selector=field("wait-case");
    for(const [name,record] of cases)selector.add(new Option(record.label,name));
    function redrawWaits(){
      const body=field("wait-rows");body.replaceChildren();
      for(const r of (cases.get(selector.value)?.rows||[])){
        const tr=body.insertRow(),w=r.response_wall_s;
        const wait=Number.isFinite(w)?(w>=60?Math.floor(w/60)+"분 ":"")+(w%60).toFixed(2)+"초":"집계 시점 대기 중";
        const sim=Number.isFinite(r.sim_after_s)?r.sim_before_s.toFixed(2)+" → "+r.sim_after_s.toFixed(2)+" s":"—";
        const usage=Number.isFinite(r.input)?r.input.toLocaleString()+" / "+r.output.toLocaleString():"—";
        for(const val of [r.call,r.action||r.outcome,wait,sim,usage])tr.insertCell().textContent=val;
      }
    }
    selector.addEventListener("change",redrawWaits);redrawWaits();
    const timestamp = new Intl.DateTimeFormat("ko-KR",{dateStyle:"medium",timeStyle:"short",timeZone:"Asia/Seoul"}).format(new Date(records[0].snapshot_utc));
    field("paper-status").textContent=timestamp+" KST 공개 기록 · "+sum("planned")+"회 배정 · "+sum("started")+"회 시작 · "+sum("terminal")+"회 종료";
    if (records.length === 4 && records.every(r => completeCost(r.conditions.A) && completeCost(r.conditions.C))) {
      const total = (arm, metric) => records.reduce((n,r) => n + r.conditions[arm][metric], 0);
      const a = total("A", "mean_usd"), c = total("C", "mean_usd");
      field("paper-findings").textContent = "네 장면에서 전체 센서는 "+total("A","wins")+"회, 선택 관측은 "+total("C","wins")+"회 성공했다. 네 에피소드의 합산 환산비는 각각 "+dollars(a)+"와 "+dollars(c)+"였다. 과제별 표에는 재질문과 실패한 명령에 든 비용도 포함한다.";
    } else {
      field("paper-findings").textContent="같은 장면에서 두 조건이 모두 종료된 짝은 "+sum("pairs")+" / "+(sum("planned")/2)+"개다. 재질문과 조작 실패에 든 호출도 총비용에 포함한다.";
    }
    field("paper-metrics").hidden=false;
  } catch {
    field("paper-status").textContent="집계 파일을 열 수 없습니다. 아래 데이터와 재현 링크에서 원자료를 볼 수 있습니다.";
  }
})();
