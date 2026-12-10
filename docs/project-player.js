"use strict";

(async () => {
  const tasks = [...document.querySelectorAll(".task-gallery a")];
  const choices = [...document.querySelectorAll(".condition-picker a")];
  const video = document.getElementById("project-video");
  const summary = document.getElementById("project-run-summary");
  const goal = document.getElementById("project-goal");
  const inspect = document.getElementById("project-inspect");
  const table = document.querySelector(".results-table");
  const defaultCase = "2026156000-E";

  const observer = new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting) return;
    table.classList.add("is-visible");
    observer.disconnect();
  });
  observer.observe(table);

  const response = await fetch("sensing-feedback/executions/index.json");
  if (!response.ok) return;
  const {cases} = await response.json();
  const runs = new Map(cases.filter(row => row.path).map(row => [row.seed + "-" + row.arm, row]));
  const representatives = new Map(tasks.map(link => [link.dataset.task, Number(link.dataset.seed)]));
  const names = new Map(tasks.map(link => [link.dataset.task, link.textContent.trim()]));
  const labels = {A: "전체 센서", C: "별도 요청", E: "동작 직후 요청"};
  const outcomes = {success: "성공", failed: "실패", timeout: "상한 종료", infrastructure_error: "실행 오류"};

  function runLink(key) {
    return "?case=" + key + "#astra-runs";
  }

  function select(key, play = false) {
    const run = runs.get(key);
    const title = names.get(run.task) + " · " + run.arm + " " + labels[run.arm];
    for (const task of tasks) {
      task.href = runLink(representatives.get(task.dataset.task) + "-" + run.arm);
      task.setAttribute("aria-current", String(task.dataset.task === run.task));
    }
    for (const choice of choices) {
      choice.href = runLink(run.seed + "-" + choice.dataset.arm);
      choice.setAttribute("aria-current", String(choice.dataset.arm === run.arm));
    }
    const directory = "sensing-feedback/executions/" + run.path + "/";
    if (video.getAttribute("src") !== directory + "episode.mp4") {
      video.pause();
      video.poster = directory + "poster.webp";
      video.src = directory + "episode.mp4";
    }
    video.setAttribute("aria-label", title);
    summary.textContent = "시드 " + run.seed + " · " + outcomes[run.status] + " · 모델 호출 " + run.calls + "회 · MuJoCo " + run.simulation_s.toFixed(2) + "초";
    goal.textContent = "모델이 받은 지시 · “" + run.goal + "”";
    inspect.href = "archive.html" + runLink(key);
    if (play) video.play().catch(() => {});
  }

  function readUrl() {
    const params = new URLSearchParams(location.search);
    const key = params.get("case");
    select(runs.has(key) ? key : defaultCase, params.get("play") === "1");
  }
  readUrl();
  window.addEventListener("popstate", readUrl);
  const example = document.querySelector("[data-case]");
  if (example) example.href = runLink(example.dataset.case);
  for (const link of [...tasks, ...choices, ...(example ? [example] : [])]) {
    link.addEventListener("click", event => {
      if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      const url = new URL(link.href);
      const key = url.searchParams.get("case");
      if (!runs.has(key)) return;
      event.preventDefault();
      if (location.href !== url.href) history.pushState(null, "", url);
      select(key, true);
      if (link === example) {
        document.getElementById("astra-runs").scrollIntoView();
      } else if (tasks.includes(link) && video.getBoundingClientRect().top > innerHeight - 90) {
        document.querySelector(".condition-picker").scrollIntoView({block: "center"});
      }
    });
  }
})().catch(() => {
  // The first video and links to the detailed archive remain usable without the dataset.
});
