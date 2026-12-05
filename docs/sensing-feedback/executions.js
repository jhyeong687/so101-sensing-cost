async function showAstraExecutions() {
  const progress = document.getElementById("cohort-progress");
  const response = await fetch("sensing-feedback/executions/index.json");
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
  const channelNames = {rgb_left:"왼쪽 RGB", rgb_right:"오른쪽 RGB", wrist_rgb:"손목 RGB", depth:"깊이",
    thermal:"열화상", "thermal-crop":"열화상 ROI", audio:"소리", touch_left:"왼손 촉각", touch_right:"오른손 촉각"};
  const board = createSensorBoard(document.getElementById("cohort-board"), document.getElementById("cohort-detail"),
    channelNames, () => video.pause());
  const turnSelect = document.getElementById("cohort-turn");
  const command = document.getElementById("cohort-command");
  const feedback = document.getElementById("cohort-feedback");
  const ledger = document.getElementById("cohort-ledger");
  let trace, packets, request = 0, shown = -1, manual = null;

  function renderTurn(mediaTime) {
    if (!trace || !packets) return;
    const sim = trace.start_sim_s + mediaTime;
    const chosen = manual !== null && Math.abs(trace.events[manual].at_s - sim) < .025 ? manual : null;
    const index = chosen ?? Math.max(0, trace.events.findLastIndex(event => event.at_s <= sim + .00001));
    if (index === shown) return;
    if (shown >= 0) ledger.rows[shown]?.removeAttribute("aria-current");
    shown = index;
    ledger.rows[index]?.setAttribute("aria-current", "step");
    turnSelect.value = String(index);
    const event = trace.events[index], packet = packets.calls[index];
    const samples = samplesFromPacket(packet, event, packets.images);
    board.setSamples(samples);
    const after = event.action?.observe_after || [];
    const target = event.action?.xyz_m?.map(value => value.toFixed(3)).join(" / ");
    const gap = event.action?.gap_mm;
    command.textContent = event.at_s.toFixed(2) + " s · " + event.skill +
      (target ? " · 목표 " + target + " m" : "") + (Number.isFinite(gap) ? " · 목표 간격 " + gap + " mm" : "") +
      (after.length ? " · 동작 뒤 요청 " + after.join(", ") : "");
    feedback.textContent = event.error ? "실행 피드백 · " + event.error :
      "전달된 채널 " + samples.size + "/8 · 응답 대기 " + event.wall_s.toFixed(1) + "초";
  }

  turnSelect.addEventListener("change", () => {
    manual = Number(turnSelect.value);
    video.pause();
    const event = trace.events[manual];
    const mediaTime = Math.max(0,event.at_s - trace.start_sim_s);
    // Several model calls may share one physics state. Seek to the first recorded
    // frame at or after that state while keeping the selected call in the board.
    const frame = Math.min(trace.frames - 1, Math.ceil(mediaTime * trace.fps - 1e-7));
    video.currentTime = (frame + .01) / trace.fps;
    renderTurn(mediaTime);
  });
  video.addEventListener("play", () => { manual = null; });
  for (const name of ["timeupdate","seeked","loadedmetadata","ended"]) {
    video.addEventListener(name, () => renderTurn(video.currentTime));
  }
  if (video.requestVideoFrameCallback) {
    const onFrame = (_, frame) => {
      renderTurn(frame.mediaTime);
      video.requestVideoFrameCallback(onFrame);
    };
    video.requestVideoFrameCallback(onFrame);
  }

  async function select(autoplay, initialCall = null) {
    const row = finished[chooser.selectedIndex];
    const dir = "sensing-feedback/executions/" + row.path + "/";
    for (const preview of document.querySelectorAll(".task-previews a")) {
      const same = new URL(preview.href).searchParams.get("case") === row.seed + "-" + row.arm;
      if (same) preview.setAttribute("aria-current", "true");
      else preview.removeAttribute("aria-current");
    }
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
    const outages = row.routing_outages || row.pre_action_outages || [];
    if (outages.length) {
      const seconds = outages.reduce((total,r) => total+r.wall_s,0);
      document.getElementById("cohort-usage").append(" · 연결 실패 " + outages.length +
        "회 (" + seconds.toFixed(1) + "초, 사용량 미확인). 총 경과는 첫 유효 요청부터 마지막 응답까지다.");
    }
    document.getElementById("cohort-trace").href = dir + "record.json";
    const id = ++request;
    shown = -1;
    manual = null;
    trace = packets = null;
    board.setSamples(new Map());
    ledger.replaceChildren();
    turnSelect.replaceChildren();
    document.getElementById("cohort-csv").href = dir + "calls.csv";
    turnSelect.disabled = true;
    command.textContent = "호출 기록을 불러오는 중";
    feedback.textContent = "";
    if (autoplay) video.play().catch(() => {});
    try {
      const files = await Promise.all(["record.json","inputs.json"].map(async name => {
        const response = await fetch(dir + name);
        if (!response.ok) throw new Error("Missing model input file");
        return response.json();
      }));
      if (id !== request) return;
      [trace, packets] = files;
      if (trace.events.length !== packets.calls.length || trace.source_sha256["turns.jsonl"] !== packets.source_turns_sha256) {
        throw new Error("Mismatched episode records");
      }
      board.setGeometry(packets.positions_mm);
      trace.events.forEach((event, i) => turnSelect.add(new Option("#" + event.call + " · " + event.skill, i)));
      for (const event of trace.events) {
        const tr = ledger.insertRow(), link = document.createElement("button");
        link.type = "button";
        link.textContent = "#" + event.call;
        link.addEventListener("click", () => {
          turnSelect.value = String(event.call - 1);
          turnSelect.dispatchEvent(new Event("change"));
        });
        tr.insertCell().append(link);
        for (const value of [event.skill, event.wall_s.toFixed(2) + "초", tokens(event.usage?.input_tokens),
            tokens(event.usage?.output_tokens), event.until_s.toFixed(2) + " s"]) tr.insertCell().textContent = value;
      }
      turnSelect.disabled = false;
      const initialIndex = trace.events.findIndex(event => event.call === initialCall);
      if (initialIndex >= 0) {
        turnSelect.value = String(initialIndex);
        turnSelect.dispatchEvent(new Event("change"));
      } else {
        renderTurn(video.currentTime);
      }
    } catch (error) {
      if (id !== request) return;
      trace = packets = null;
      command.textContent = "이 실행의 센서 입력 기록을 불러오지 못했다.";
    }
  }
  function selectFromUrl(url, play = false) {
    const selected = finished.findIndex(row => row.seed + "-" + row.arm === url.searchParams.get("case"));
    chooser.selectedIndex = selected >= 0 ? selected : 0;
    select(play, selected >= 0 ? Number(url.searchParams.get("call")) : null);
  }
  const address = new URL(location.href);
  selectFromUrl(address, address.searchParams.get("play") === "1" && address.searchParams.has("case"));
  document.querySelectorAll('.study a[href^="?case="]').forEach(link => link.addEventListener("click", event => {
    if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    const url = new URL(link.href);
    history.pushState(null, "", url);
    selectFromUrl(url, url.searchParams.get("play") === "1");
    document.getElementById("cohort-player").scrollIntoView();
  }));
  window.addEventListener("popstate", () => selectFromUrl(new URL(location.href)));
  chooser.addEventListener("change", () => {
    const row = finished[chooser.selectedIndex];
    const url = new URL(location.href);
    url.search = "";
    url.searchParams.set("case", row.seed + "-" + row.arm);
    url.hash = "astra-runs";
    history.replaceState(null, "", url);
    select(true);
  });
  document.getElementById("cohort-player").hidden = false;
}
showAstraExecutions().catch(() => {
  document.getElementById("cohort-progress").textContent = "실행 기록을 불러오지 못했다.";
});
