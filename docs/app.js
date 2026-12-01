"use strict";

const byId = (id) => document.getElementById(id);
const ui = {
  console: byId("console"), error: byId("load-error"), play: byId("play"), listen: byId("listen"),
  seek: byId("seek"), time: byId("time"), phase: byId("phase"), camera: byId("camera"),
  thermal: byId("thermal"), wave: byId("wave"), pads: [byId("pad-l"), byId("pad-r")],
};
const cameraViews = {
  rgb_left: ["SCENE / L", "로봇 좌측 고정 RGB 카메라."],
  rgb_right: ["SCENE / R", "로봇 우측 고정 RGB 카메라."],
  wrist_rgb: ["WRIST / RGB", "그리퍼와 함께 움직이는 손목 RGB 카메라."],
  depth: ["WRIST / Z", "손목 깊이 카메라의 광축 방향 거리."],
};
let palette;
const phaseNames = {ready:"준비",approach:"접근",close:"턱 닫기",hold:"파지 유지",release:"턱 열기",retract:"후퇴"};
const svgNs = "http://www.w3.org/2000/svg";
let recording;
let frames = [];
let index = 0;
let view = "rgb_left";
let isPlaying = false;
let soundOn = false;
let startWall = 0;
let startTime = 0;
let rafId = 0;
let clipEnd = 0;
let waveCursor;
let moveForceCursor;
let moveSpectrumCursor;
let audio;
let renderPads;
let currentThermalPixel;
const tempContext = ui.thermal.getContext("2d");
const tempBuffer = tempContext.createImageData(32, 24);

function svg(name, attrs) {
  const el = document.createElementNS(svgNs, name);
  Object.entries(attrs).forEach(([key, value]) => el.setAttribute(key, value));
  return el;
}
function fmt(value, digits) {
  return Number.isFinite(value) ? value.toFixed(digits) : "—";
}
function clamp(value, min, max) { return Math.min(max, Math.max(min, value)); }

function updateThermal(frame) {
  const [lo, hi] = recording.thermal_Cscale;
  let k = 0;
  for (const row of frame.thermal_C) {
    for (const value of row) {
      const t = clamp((value-lo)/(hi-lo), 0, 1) * (palette.length-1);
      const a = Math.floor(t), b = Math.min(a+1,palette.length-1);
      for (let c=0;c<3;c++) tempBuffer.data[k++] = palette[a][c]+(palette[b][c]-palette[a][c])*(t-a);
      tempBuffer.data[k++] = 255;
    }
  }
  tempContext.putImageData(tempBuffer, 0, 0);
  const text = frame.thermal_range_C.map(v => fmt(v,1)).join("–") + " °C";
  byId("therm-range").textContent = text;
  if (currentThermalPixel) updatePixelTitle();
}
function updatePixelTitle() {
  const [x,y] = currentThermalPixel;
  ui.thermal.title = "픽셀 (" + x + ", " + y + ") · " + fmt(frames[index].thermal_C[y][x],2) + " °C";
}
ui.thermal.addEventListener("pointermove", (event) => {
  if (!frames.length) return;
  const area = ui.thermal.getBoundingClientRect();
  const scale = Math.min(area.width / 32, area.height / 24);
  const x = Math.floor((event.clientX - area.left - (area.width-scale*32)/2)/scale);
  const y = Math.floor((event.clientY - area.top - (area.height-scale*24)/2)/scale);
  if (x < 0 || x >= 32 || y < 0 || y >= 24) { currentThermalPixel = null; ui.thermal.removeAttribute("title"); return; }
  currentThermalPixel = [x,y]; updatePixelTitle();
});
function setupWave() {
  const peaks = frames.flatMap(frame => frame.audio_peaks);
  const maxPeak = peaks.reduce((peak, value) => Math.max(peak,value), 0) || 1;
  const d = [];
  for (let x=0; x<500; x++) {
    const lo = Math.floor(x*peaks.length/500);
    const hi = Math.min(peaks.length,Math.max(lo+1,Math.floor((x+1)*peaks.length/500)));
    let peak = 0;
    for(let i=lo; i<hi; i++) peak = Math.max(peak,peaks[i]);
    const height = Math.max(.45, 47*peak/maxPeak);
    d.push("M"+x+" "+(53-height).toFixed(1)+"v"+(height*2).toFixed(1));
  }
  [13,53,93].forEach(y=>ui.wave.append(svg("line",{x1:0,y1:y,x2:500,y2:y,stroke:"#29332b","stroke-width":1})));
  ui.wave.append(svg("path",{d:d.join(""),stroke:"#829d7e","stroke-width":1,fill:"none"}));
  waveCursor = svg("line",{x1:1,y1:0,x2:1,y2:106,stroke:"#c7fc73","stroke-width":2});
  ui.wave.append(waveCursor);
  ui.wave.setAttribute("aria-label","합성 오디오의 시간별 피크 파형. 표시 범위 ±"+fmt(maxPeak,3)+" FS.");
}
function draw(frameIndex, clock) {
  const frame = frames[frameIndex];
  index = frameIndex;
  ui.seek.value = frameIndex;
  ui.seek.setAttribute("aria-valuetext",fmt(frame.t,2)+"초");
  ui.time.textContent = fmt(clock ?? frame.t,2)+" / "+fmt(clipEnd,2)+" s";
  ui.phase.textContent = phaseNames[frame.phase] || frame.phase;
  ui.camera.src = frame[view];
  byId("depth-empty").hidden = view !== "depth" || frame.depth_valid_pct !== 0;
  ui.camera.alt = cameraViews[view][1]+" "+fmt(frame.t,2)+"초 화면.";
  byId("view-id").textContent = cameraViews[view][0];
  byId("camera-note").textContent = cameraViews[view][1] + (view === "depth" ? " 색 범위 "+recording.depth_mscale.join("–")+" m." : "");
  updateThermal(frame); renderPads(frame);
  byId("rms").textContent = fmt(frame.audio_dbfs,1)+" dBFS";
  byId("ee").textContent = frame.ee_m.map(v=>fmt(v,3)).join(" / ")+" m";
  byId("valid").textContent = fmt(frame.depth_valid_pct,1)+" %";
  moveForceCursor(clock??frame.t); moveSpectrumCursor((clock??frame.t)/clipEnd);
  const pos = clamp((clock??frame.t)/clipEnd*500,1,499);
  waveCursor.setAttribute("x1",pos); waveCursor.setAttribute("x2",pos);
}
function setPlayState(on) {
  isPlaying = on;
  ui.play.querySelector(".play-text").textContent = on ? "멈춤" : "재생";
  ui.play.querySelector(".play-icon").textContent = on ? "Ⅱ" : "▶";
  ui.play.setAttribute("aria-label",on ? "측정 기록 일시정지" : "측정 기록 재생");
}
function pause() {
  cancelAnimationFrame(rafId);
  if (audio) audio.pause();
  setPlayState(false);
}
function syncAudio(t) {
  if (!audio || !soundOn) return;
  audio.currentTime = Math.max(0,t);
  if (isPlaying) audio.play().catch(() => {
    soundOn = false;
    updateListen();
  });
}
function updateListen() {
  ui.listen.setAttribute("aria-pressed",String(soundOn));
  ui.listen.textContent = soundOn ? "소리 끄기" : "소리 듣기";
}
function tick(now) {
  if (!isPlaying) return;
  const t = startTime + (now-startWall)/1000;
  if (t >= clipEnd) {
    draw(frames.length-1,clipEnd); pause(); return;
  }
  let next = index;
  while (next+1<frames.length && frames[next+1].t<=t+1e-7) next++;
  if (next !== index) draw(next,t);
  else {
    ui.time.textContent = fmt(t,2)+" / "+fmt(clipEnd,2)+" s";
    moveForceCursor(t); moveSpectrumCursor(t/clipEnd);
    const x = clamp(t/clipEnd*500,1,499); waveCursor.setAttribute("x1",x); waveCursor.setAttribute("x2",x);
  }
  rafId = requestAnimationFrame(tick);
}
function start() {
  if (isPlaying) return;
  if (index === frames.length-1) draw(0);
  startWall = performance.now(); startTime = frames[index].t;
  setPlayState(true); syncAudio(startTime); rafId = requestAnimationFrame(tick);
}
ui.play.addEventListener("click",() => { if(isPlaying) pause(); else start(); });
ui.listen.addEventListener("click", () => {
  soundOn = !soundOn; updateListen();
  if (!soundOn) audio.pause();
  else if (isPlaying) syncAudio(frames[index].t);
  else start();
});
ui.seek.addEventListener("input",() => {
  const to = Number(ui.seek.value);
  draw(to); startTime = frames[to].t; startWall = performance.now(); syncAudio(startTime);
});
document.querySelectorAll("[data-view]").forEach(button=>button.addEventListener("click",()=>{
  view = button.dataset.view;
  document.querySelectorAll("[data-view]").forEach(b=>b.setAttribute("aria-pressed",String(b===button)));
  if(frames.length) draw(index);
}));
document.addEventListener("visibilitychange",()=>{ if(document.hidden && isPlaying) pause(); });
async function load() {
  try {
    const response = await fetch("media/trace.json");
    if (!response.ok) throw new Error("trace");
    recording = await response.json();
    frames = recording.frames;
    if (!frames?.length || !recording.taxel_xy_mm?.length) throw new Error("samples");
    clipEnd = recording.duration_s;
    palette = recording.thermal_palette.map(hex => [1,3,5].map(start=>parseInt(hex.slice(start,start+2),16)));
    document.querySelector(".color-scale i").style.background = "linear-gradient(90deg,"+recording.thermal_palette.join(",")+")";
    audio = new Audio(recording.audio); audio.preload = "metadata";
    renderPads = setupTactilePanel(recording); setupWave();
    moveForceCursor = setupForceTimeline(frames,clipEnd,recording.dt_s);
    moveSpectrumCursor = setupAudioViews(recording.audio,recording.audio_hz);
    byId("temp-lo").textContent = recording.thermal_Cscale[0]+" °C";
    byId("temp-hi").textContent = recording.thermal_Cscale[1]+" °C";
    byId("run-meta").textContent = frames.length+" FRAMES · "+fmt(1/recording.dt_s,1)+" Hz";
    ui.seek.max = frames.length-1; draw(0);
    const peakFrame = frames.reduce((best,f,i) => {
      const force = f.normal_N.reduce((a,b)=>a+b,0);
      return force > best.force ? {force,index:i} : best;
    },{force:0,index:0});
    const jump = byId("jump");
    jump.disabled = peakFrame.force===0;
    const padJump = byId("pad-peak-jump");
    padJump.disabled = jump.disabled;
    function showPeak() { pause(); draw(peakFrame.index); }
    jump.addEventListener("click",showPeak);
    padJump.addEventListener("click",showPeak);
    if (location.hash==="#tactile" && !jump.disabled) {
      showPeak();
      document.querySelector('[data-pad-mode="oblique"]').click();
      byId("vectors").click();
    }
    ui.play.disabled = ui.listen.disabled = ui.seek.disabled = false;
  } catch (error) {
    byId("run-meta").textContent = "기록 연결 오류";
    ui.error.textContent = "측정 기록을 열 수 없습니다. 네트워크 연결을 확인하거나 아래 JSON 파일을 내려받으세요.";
    ui.error.hidden = false;
    console.error("Sensor replay failed to load", error);
  } finally { ui.console.setAttribute("aria-busy","false"); }
}
setupSkillbookUI(
  viewName => {
    view=viewName;
    document.querySelectorAll("[data-view]").forEach(button=>button.setAttribute("aria-pressed",String(button.dataset.view===view)));
    if(frames.length) draw(index);
  },
  () => {
    if(audio)audio.pause();
    soundOn=false; updateListen();
  }
);
load();

const monitorFrame = document.getElementById("paired-monitor");
window.addEventListener("message", event => {
  if (event.origin !== location.origin || event.source !== monitorFrame.contentWindow) return;
  if (event.data?.type === "monitor-height" && Number.isFinite(event.data.height)) {
    monitorFrame.style.height = Math.min(5000, Math.max(300, Math.ceil(event.data.height))) + "px";
  }
});
