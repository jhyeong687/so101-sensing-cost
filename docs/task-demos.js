"use strict";

const demoVideo = document.getElementById("task-film");
const demoCases = document.getElementById("task-cases");
const demoMoments = document.getElementById("task-moments");
const demoNow = document.getElementById("task-now");
const demoData = document.getElementById("task-data");
const demoResult = document.getElementById("task-result");

const demoCatalog = {
  warming: {task:"thermal_strip", path:"media/lab-tasks/warming", label:"용액이 34 °C에 도달해 시험지를 담그는 시연"},
  below: {task:"thermal_strip", path:"media/lab-tasks/below", label:"12초 동안 용액 온도를 확인하고 시험지를 건조하게 유지하는 시연"},
  dropper: {task:"dropper",path:"media/lab-tasks/dropper",label:"스포이드 양쪽 버튼을 눌러 종이에 물 한 방울을 떨어뜨리는 시연"},
  can: {task:"can",path:"media/monitor/can-grasp",poster:"media/monitor/can-poster.webp",data:"media/monitor/can.json",label:"금속 캔 약한 파지와 강한 파지 시연"},
};
const demoCommands = {
  thermal_strip:"용액이 34 °C에 도달하면 시험지 끝을 반 초 이상 담갔다가 꺼내 색을 확인해 줘. 12초까지 도달하지 않으면 담그지 말고 완료해 줘.",
  dropper:"스포이드의 양쪽 버튼을 눌러 종이 원 안에 물 한 방울을 떨어뜨려 줘. 자국을 확인하고 버튼을 놓은 뒤 완료해 줘.",
  can:"금속 캔을 가볍게 들어 올려 내려놓고, 다시 더 단단히 잡아 외피 변형을 확인해 줘.",
};
const demoButtons = [...document.querySelectorAll("[data-task]")];
const caseButtons = [...document.querySelectorAll("[data-case]")];
const cachedDemos = new Map();
const demoVideos = new Map();
let demoKey, demoRecording, seekTicket = 0;

async function seekDemo(key,time) {
  const ticket = ++seekTicket;
  demoVideo.pause();
  try {
    if (!demoVideos.has(key)) demoVideos.set(key,fetchReplaySource(demoCatalog[key].path+".mp4"));
    const source = await demoVideos.get(key);
    if (key !== demoKey || ticket !== seekTicket) return;
    if (demoVideo.src !== source) {
      const metadata = new Promise((resolve,reject)=>{
        demoVideo.addEventListener("loadedmetadata",resolve,{once:true});
        demoVideo.addEventListener("error",reject,{once:true});
      });
      demoVideo.preload = "auto";
      demoVideo.src = source;
      demoVideo.load();
      await metadata;
    }
    if (key === demoKey && ticket === seekTicket) demoVideo.currentTime = time;
  } catch {
    demoVideos.delete(key);
    if (key === demoKey && ticket === seekTicket) demoResult.textContent = "영상 시점을 열지 못했다.";
  }
}


function demoMarkers(key, recording) {
  const a = recording.audit;
  switch (key) {
    case "warming":
      return {
        summary: a.trigger.sim_t_s.toFixed(2)+"초 · 열화상 "+a.trigger.temperature_C.toFixed(2)+" °C에서 진행 결정",
        moments: [[a.trigger.sim_t_s,"임계값 확인",.02],[a.first_immersion_s+.65,"시험지 담그기"],[recording.terminal_s,"색 판독"]],
      };
    case "below":
      return {summary:"12초까지 최대 "+a.highest_observed_C.toFixed(2)+" °C · 시험지 건조 유지",
              moments:[[4.00,"같은 시점 비교"],[recording.terminal_s,"미도달 판정",.02]]};
    case "dropper":
      return {summary:a.paper_contact_s.toFixed(2)+"초 · 종이 원에 한 방울 도착",
              moments:[[Math.max(.25,a.release_s-.22),"분주 직전"],[a.paper_contact_s+.12,"종이 자국"]]};
    case "can":
      return {summary:"하중 해제 후 캔 외피에 "+a.final_residual_mm.toFixed(2)+" mm 잔류 변형",
              moments:[[5.5,"가볍게 들어 올리기"],[a.yield_s[0],"첫 잔류 변형"]]};
  }
}

async function showDemo(key,remember=false) {
  if (key === demoKey) return;
  const item = demoCatalog[key];
  demoVideo.pause();
  const initial = demoKey === undefined && key === "warming";
  demoKey = key;
  if(remember)rememberReplay("demo",key);
  const materialLink=new URL(location.href);
  materialLink.searchParams.set("demo",key);
  materialLink.searchParams.set("material",key==="can"?"can-long":key);
  materialLink.hash="materials";
  document.getElementById("task-material").href=materialLink.href;
  seekTicket++;
  demoMoments.replaceChildren();
  demoRecording = undefined;
  demoNow.hidden = true;
  demoResult.textContent = "계측 기록 불러오는 중";
  demoCases.hidden = item.task !== "thermal_strip";
  for (const button of demoButtons) button.setAttribute("aria-pressed",String(button.dataset.task === item.task));
  for (const button of caseButtons) button.setAttribute("aria-pressed",String(button.dataset.case === key));
  document.getElementById("task-command").textContent = demoCommands[item.task];
  demoVideo.setAttribute("aria-label",item.label);
  demoVideo.poster = item.poster || item.path+".webp";
  demoData.href = item.data || item.path+".json";
  if (!initial) {
    demoVideo.preload = "none";
    demoVideo.src = item.path+".mp4";
    demoVideo.load();
    if (remember && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
      const frame = demoVideo.getBoundingClientRect();
      if (frame.top < innerHeight && frame.bottom > 0) demoVideo.play().catch(() => {});
    }
  }

  try {
    if (!cachedDemos.has(key)) {
      cachedDemos.set(key,fetch(demoData.href).then(response=>{
        if (!response.ok) throw new Error("Demo data unavailable");
        return response.json();
      }));
    }
    const rec = await cachedDemos.get(key);
    if (key !== demoKey) return;
    demoRecording = rec;
    const {summary,moments} = demoMarkers(key,rec);
    demoResult.textContent = summary;
    for (const [time,label,offset=0] of moments) {
      const button = document.createElement("button");
      button.type = "button";
      const stamp = document.createElement("span");
      stamp.textContent = time.toFixed(2)+" s";
      button.append(stamp,document.createTextNode(label));
      button.addEventListener("click",()=>seekDemo(key,Math.max(0,time+offset-(rec.start_s || 0))));
      demoMoments.append(button);
    }
  } catch {
    cachedDemos.delete(key);
    if (key === demoKey) demoResult.textContent = "계측 기록을 불러오지 못했다.";
  }
}
function showDemoTime() {
  if (!demoRecording?.start_s || demoVideo.readyState < 2) return;
  const rows = demoRecording.rows;
  const index = Math.min(rows.length-1,Math.round(demoVideo.currentTime*demoRecording.sample_hz));
  const row = rows[index];
  const readings = [row.sim_t_s.toFixed(2)+" s",row.phase];
  if (Number.isFinite(row.observed_C)) readings.push("마지막 열 판독 "+row.observed_C.toFixed(2)+" °C");
  if (Number.isFinite(row.immersion_s)) readings.push("담금 "+row.immersion_s.toFixed(2)+" s");
  if (Number.isFinite(row.squeeze_mm)) readings.push("버튼 이동 "+row.squeeze_mm.toFixed(1)+" mm");
  demoNow.textContent = readings.join(" · ");
  demoNow.hidden = false;
}
for (const event of ["timeupdate","seeked"]) demoVideo.addEventListener(event,showDemoTime);

for (const button of demoButtons) {
  button.addEventListener("click",()=>showDemo(button.dataset.task === "thermal_strip" ? "warming" : button.dataset.task,true));
}
for (const button of caseButtons) button.addEventListener("click",()=>showDemo(button.dataset.case,true));

const requestedDemo = new URLSearchParams(location.search).get("demo");
if (Object.hasOwn(demoCatalog,requestedDemo)) showDemo(requestedDemo);
else loadReplayNear(document.getElementById("demos"), () => { if (!demoKey) showDemo("warming"); });
