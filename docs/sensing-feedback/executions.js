async function showAstraExecutions() {
  const progress = document.getElementById("cohort-progress");
  const response = await fetch("executions/index.json");
  if (!response.ok) throw new Error("Missing experiment snapshot");
  const snapshot = await response.json();
  const finished = snapshot.cases.filter(row => row.path);
  const date = new Intl.DateTimeFormat("ko-KR", {
    timeZone: "Asia/Seoul", month: "long", day: "numeric", hour: "2-digit", minute: "2-digit"
  }).format(new Date(snapshot.as_of_utc));
  progress.textContent = date + " KST 공개 기록 · 배정 " + snapshot.cases.length + "회 중 종료 " +
    finished.length + "회 · 종료한 모든 조건의 영상을 배정 순서로 볼 수 있다.";
  if (!finished.length) return;
  const names = {warm_transfer: "단단한 통 이송", can_transfer: "얇은 캔 이송",
    dropper: "스포이드 한 방울", thermal_window: "순간 가열 시험지"};
  const arms = {A: "A 전체", C: "C 선택", E: "E 동작 직후"};
  const outcomes = {success: "성공", failed: "실패", timeout: "상한 종료", infrastructure_error: "실행 오류"};
  const chooser = document.getElementById("cohort-case");
  const video = document.getElementById("cohort-film");
  for (const row of finished) {
    chooser.add(new Option([names[row.task], arms[row.arm], row.seed, outcomes[row.status]].join(" · "), row.slot));
  }
  function select(autoplay) {
    const row = finished[chooser.selectedIndex];
    const dir = "executions/" + row.path + "/";
    const speed = video.playbackRate;
    video.poster = dir + "poster.webp";
    video.src = dir + "episode.mp4";
    video.defaultPlaybackRate = speed;
    video.playbackRate = speed;
    document.getElementById("cohort-goal").textContent = "모델이 받은 지시　“" + row.goal + "”";
    document.getElementById("cohort-clock").textContent = "MuJoCo " + row.simulation_s.toFixed(2) +
      "초 · 응답 대기 포함 " + Math.floor(row.elapsed_s / 60) + "분 " + (row.elapsed_s % 60).toFixed(1) + "초";
    const tokens = n => n == null ? "미확인" : n.toLocaleString("ko-KR");
    const cost = row.estimated_usd == null ? "미확인" : "$" + row.estimated_usd.toFixed(4);
    document.getElementById("cohort-usage").textContent = "모델 호출 " + row.calls + "회 · 사용 기록 " +
      row.receipts + "건 · 입력 " + tokens(row.input_tokens) + "토큰 · 출력 " + tokens(row.output_tokens) +
      "토큰 · API 단가 환산 " + cost;
    document.getElementById("cohort-trace").href = dir + "record.json";
    if (autoplay) video.play().catch(() => {});
  }
  select(false);
  chooser.addEventListener("change", () => select(true));
  document.getElementById("cohort-player").hidden = false;
}
showAstraExecutions().catch(() => {
  document.getElementById("cohort-progress").textContent = "실행 기록을 불러오지 못했다.";
});
