"use strict";
(async () => {
  const id = name => document.getElementById(name);
  const video = id("agent-film"), cases = id("film-case"), calls = id("film-call");
  const root = "../media/astra/";
  const grades = {success:"성공", failed:"조작 실패", timeout:"호출 상한 종료", infrastructure_error:"서비스 중단"};
  let records = [], current, request = 0, loading, objectUrl;
  function seek(seconds) {
    if (video.readyState >= 1) video.currentTime = Math.min(seconds, Math.max(0, video.duration - 1/current.fps));
  }
  async function load() {
    const ticket = ++request;
    loading?.abort();
    loading = new AbortController();
    const options = {signal:loading.signal};
    current = null;
    video.pause();
    if (objectUrl) { URL.revokeObjectURL(objectUrl); objectUrl = null; }
    video.removeAttribute("src"); video.load(); id("film-player").hidden = true;
    if (!cases.value) {
      video.removeAttribute("poster");
      id("film-status").textContent = "이 과제에서 종료 판정까지 확인한 영상이 올라오면 이곳에 표시됩니다.";
      return;
    }
    id("film-status").textContent = "종료 판정과 영상 기록을 읽고 있습니다.";
    const directory = root + cases.value + "/";
    try {
      const response = await fetch(directory + "record.json",options);
      if (!response.ok) throw Error("record");
      const data = await response.json();
      if (ticket !== request) return;
      const film = await fetch(directory + "episode.mp4",options);
      if (!film.ok) throw Error("film");
      const blob = await film.blob();
      if (ticket !== request) return;
      objectUrl = URL.createObjectURL(blob);
      current = data;
      const e = data.endpoint;
      id("film-status").textContent = (grades[e.recorded_outcome] || e.recorded_outcome) +
        " · 모델 응답 기록 " + data.events.length + "건 · " + (data.frames === 1 ? "물리 동작 전 종료 · 초기 장면" :
        "MuJoCo " + data.start_sim_s.toFixed(2) + "–" + e.final_sim_s.toFixed(2) + " s") +
        " · 종료 사유 " + e.recorded_reason;
      video.poster = directory + "poster.webp"; video.dataset.file = directory + "episode.mp4"; video.src = objectUrl;
      id("film-mp4").href = directory + "episode.mp4";
      id("film-json").href = directory + "record.json"; id("film-npz").href = directory + "sensors.npz";
      id("film-contact").disabled = data.peak_bilateral_media_s === 0;
      calls.replaceChildren(new Option("호출 선택",""), ...data.events.map(r =>
        new Option("#"+r.call+"  "+r.skill+"  ·  "+r.at_s.toFixed(2)+" s"+(r.error?" · 오류":""), r.call)));
      id("film-player").hidden=false;
    } catch {
      if (ticket === request) id("film-status").textContent = "영상 기록을 열 수 없습니다.";
    }
  }
  function selectCases() {
    const filtered = records.filter(r=>r.cohort===id("film-cohort").value && r.task===id("film-task").value);
    cases.replaceChildren(...filtered.map(r=>new Option(r.case+" · "+(grades[r.outcome]||r.outcome),r.path)));
    cases.disabled=!filtered.length; load();
  }
  calls.addEventListener("change",()=>{
    const event=current?.events.find(r=>r.call===Number(calls.value));
    if(event) seek(event.at_s-current.start_sim_s);
  });
  id("film-contact").addEventListener("click",()=>{if(current)seek(current.peak_bilateral_media_s);});
  for(const name of ["film-cohort","film-task"]) id(name).addEventListener("change",selectCases);
  cases.addEventListener("change",load);
  try {
    const response=await fetch(root+"index.json");
    if(!response.ok)throw Error("index");
    records=await response.json();selectCases();
  } catch {id("film-status").textContent="영상 목록을 열 수 없습니다.";}
})();
