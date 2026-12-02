"use strict";

(async () => {
  const get=id=>document.getElementById(id);
  const status=get("paper-status");
  const money=value=>Number.isFinite(value)?"$"+value.toFixed(3):"미상";
  const ratio=value=>Number.isFinite(value)?value.toFixed(2)+"×":"미상";
  const labels={A:"A · 전체 센서", B:"B · 고정 묶음", C:"C · 단계별 선택", D:"D · 선택과 기억"};
  function row(target, values) {
    const line=target.insertRow();
    for(const value of values)line.insertCell().textContent=value;
  }
  try {
    const response=await fetch("data/summary.json");
    if(!response.ok)throw new Error("No published result");
    const report=await response.json();
    if(!report.completed_episodes || report.engineering)throw new Error("No held-out results");
    const conditions=Object.entries(report.conditions);
    for(const [key, group] of conditions) {
      row(get("paper-conditions"),[labels[key],group.success+"/"+group.episodes,group.mean_calls.toFixed(1),
          money(group.mean_usd),money(group.usd_per_success)]);
    }
    const maxCost=Math.max(...conditions.map(([,group])=>group.mean_usd??0));
    if(maxCost>0 && conditions.every(([,group])=>Number.isFinite(group.mean_usd))) {
      for(const [key,group] of conditions) {
        const line=document.createElement("div");
        line.className="paper-bar";
        const label=document.createElement("span");
        label.textContent=labels[key];
        const bar=document.createElement("meter");
        bar.min=0;
        bar.max=maxCost;
        bar.value=group.mean_usd;
        bar.setAttribute("aria-label",labels[key]+" 에피소드당 평균 환산비");
        const amount=document.createElement("b");
        amount.textContent=money(group.mean_usd);
        line.append(label,bar,amount);
        get("paper-cost-bars").append(line);
      }
      get("paper-cost-chart").hidden=false;
    }
    for(const pair of report.matched_pairs) {
      row(get("paper-pairs"),[String(pair.seed),[pair.success_A,pair.success_C].map(x=>x?"성공":"실패").join(" / "),
          ratio(pair.call_ratio_C_over_A),ratio(pair.per_call_estimate_ratio_C_over_A),ratio(pair.estimate_ratio_C_over_A),
          ratio(pair.estimate_ratio_C_over_A_at_uncached_read_rate)]);
    }
    status.textContent=report.completed_episodes+" / "+report.planned_episodes+"회 종료 · 같은 시드 "+report.matched_pairs.length+"쌍";
    if(Array.isArray(report.unfinished_episodes)){
      status.textContent+=" · 시작 후 미종료 "+report.unfinished_episodes.length+"회 · 미시작 "+report.unstarted_episodes+"회";
    }
    get("paper-findings").textContent="완료한 실행 "+report.completed_episodes+"회에서 "
      +conditions.map(([key,group])=>labels[key]+" "+group.success+" / "+group.episodes+" 성공").join(", ")+"을 관측했다.";
    get("paper-metrics").hidden=false;
    get("paper-download").hidden=false;
  } catch {
    status.textContent="공개 집계가 준비되는 동안 실행 규약과 판정 기준을 볼 수 있습니다.";
  }
})();
