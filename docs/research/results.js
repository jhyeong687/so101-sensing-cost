"use strict";
(async () => {
  const field = id => document.getElementById(id);
  const names = {warm_transfer:"단단한 통 이송", thermal_window:"가열 시험지", dropper:"스포이드 분주", can_transfer:"얇은 캔 이송"};
  const grade = arm => arm.terminal ? arm.wins + " / " + arm.terminal : "—";
  try {
    const response = await fetch("data/agent-study.json");
    if (!response.ok) throw Error("data");
    const records = Object.values(await response.json());
    const sum = metric => records.reduce((n,r) => n+r[metric],0);
    for (const row of records) {
      const tr = field("paper-conditions").insertRow();
      const cells = [names[row.task],grade(row.conditions.A),grade(row.conditions.C),row.pairs+" / "+row.matched.assigned_pairs];
      for (const value of cells) tr.insertCell().textContent = value;
      const usage = tr.insertCell();
      if (row.attempted) {
        const link=document.createElement("a");
        link.href="https://github.com/jhyeong687/so101-sensing-cost/blob/main/experiments/2026-12-02/data/agents/"+row.task+"/transport-calls.csv";
        link.textContent = row.received+" / "+row.attempted;
        usage.append(link);
      } else usage.textContent="0 / 0";
      tr.insertCell().textContent=row.received?"$"+row.confirmed_equivalent_usd.toFixed(3):"—";
    }
    const timestamp = new Intl.DateTimeFormat("ko-KR",{dateStyle:"medium",timeStyle:"short",timeZone:"Asia/Seoul"}).format(new Date(records[0].snapshot_utc));
    field("paper-status").textContent=timestamp+" KST 공개 기록 · "+sum("planned")+"회 배정 · "+sum("started")+"회 시작 · "+sum("terminal")+"회 종료";
    field("paper-findings").textContent="같은 장면에서 두 조건이 모두 종료된 짝은 "+sum("pairs")+" / "+(sum("planned")/2)+"개다. 관측을 아끼는 효과는 재질문과 조작 실패에 든 호출까지 포함해 평가한다.";
    field("paper-metrics").hidden=false;
  } catch {
    field("paper-status").textContent="집계 파일을 열 수 없습니다. 아래 데이터와 재현 링크에서 원자료를 볼 수 있습니다.";
  }
})();
