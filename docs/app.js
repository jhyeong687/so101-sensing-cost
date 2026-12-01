"use strict";

const byId = (id) => document.getElementById(id);
const ui = {
  console: byId("console"), error: byId("load-error"), play: byId("play"), listen: byId("listen"),
  seek: byId("seek"), time: byId("time"), phase: byId("phase"),
  thermal: byId("thermal"), wave: byId("wave"), pads: [byId("pad-l"), byId("pad-r")],
};
const cameraViews = {
  thermal_rgb: ["MLX90640 / RGB", "가상 RGB를 고정 열화상과 같은 위치·각도·화각으로 렌더링합니다. 두 영상은 열화상 한 장이 완성되는 0.25초 간격으로 갱신합니다."],
  close: ["GRIP / CLOSE", "양쪽 손끝과 금속 캔의 접촉을 확대하는 연구자용 카메라."],
  rgb_left: ["SCENE / L", "로봇 좌측 고정 RGB 카메라."],
  rgb_right: ["SCENE / R", "로봇 우측 고정 RGB 카메라."],
  wrist_rgb: ["WRIST / RGB", "그리퍼와 함께 움직이는 손목 RGB 카메라."],
  depth: ["WRIST / Z", "손목 깊이 카메라의 광축 방향 거리."],
};
let palette;
const phaseNames = {ready:"준비",approach:"접근",close:"턱 닫기",hold:"파지 유지",lift:"들어 올리기",hold_lift:"공중 파지",lower:"내려놓기",gentle_close:"가볍게 잡기",strong_close:"더 단단히 잡기",ease:"힘 풀기",release:"턱 열기",retract:"후퇴"};
const svgNs = "http://www.w3.org/2000/svg";
let recording;
let frames = [];
let index = 0;
let view = "thermal_rgb";
let paintThermalRgb;
let isPlaying = false;
let soundOn = false;
const cameraMovie=byId("skill-camera");
let shellRows=[], phases=[], tactileFrames=[], movieChannels=[], tactileIndex=0, initialPreview=true;
let rafId = 0;
let clipEnd = 0;
let waveCursor;
let moveForceCursor;
let moveSpectrumCursor;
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
  if(!frames.length || index<0)return;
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
  ui.seek.value = tactileIndex;
  ui.seek.setAttribute("aria-valuetext",fmt(clock??frame.t,2)+"초");
  ui.time.textContent = fmt(clock ?? frame.t,2)+" / "+fmt(clipEnd,2)+" s";
  const aligned=view==="thermal_rgb" && Boolean(paintThermalRgb);
  ui.console.dataset.camera=aligned?"aligned":"other";
  if(aligned)paintThermalRgb(byId("aligned-camera"),frameIndex);
  else{
    const tile=movieChannels.indexOf(view);
    cameraMovie.style.transform="translate("+(-100*(tile%3)/3)+"%,"+(-50*Math.floor(tile/3))+"%)";
  }
  byId("camera-title").textContent=aligned?"열화상과 같은 시야 RGB":"카메라";
  byId("depth-empty").hidden = view !== "depth" || frame?.depth_valid_pct !== 0;
  byId("view-id").textContent=aligned?(frame?frame.t.toFixed(2)+" s":"첫 측정 0.25 s"):cameraViews[view][0];
  byId("camera-note").textContent=cameraViews[view][1]+(view==="depth"?" 색 범위 "+recording.depth_mscale.join("–")+" m.":"");
  byId("thermal-time").textContent=frame?frame.t.toFixed(2)+" s":"첫 측정 0.25 s";
  byId("rms-time").textContent=frame?(frame.t-recording.dt_s).toFixed(2)+"–"+frame.t.toFixed(2)+" s":"첫 구간 대기";
  if(frame)updateThermal(frame);
  else{
    tempContext.clearRect(0,0,32,24);ui.thermal.removeAttribute("title");
    byId("therm-range").textContent="—";
  }
  renderPads(tactileFrames[tactileIndex]);
  byId("rms").textContent=frame?fmt(frame.audio_dbfs,1)+" dBFS":"—";
  byId("ee").textContent=frame?frame.ee_m.map(v=>fmt(v,3)).join(" / ")+" m":"—";
  byId("valid").textContent=frame?fmt(frame.depth_valid_pct,1)+" %":"—";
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
  cameraMovie.pause();
  setPlayState(false);
}
function updateListen() {
  cameraMovie.muted=!soundOn;
  ui.listen.setAttribute("aria-pressed",String(soundOn));
  ui.listen.textContent = soundOn ? "소리 끄기" : "소리 듣기";
}
function selectCamera(viewName) {
  view=viewName==="thermal_rgb" && paintThermalRgb===null?"close":viewName;
  document.querySelectorAll("[data-view]").forEach(button=>button.setAttribute("aria-pressed",String(button.dataset.view===view)));
  if(renderPads)displayTime(tactileIndex/100,true);
}
function displayTime(t,refresh=false){
  const k=clamp(Math.floor(t*100+.00011),0,tactileFrames.length-1);
  const low=clamp(Math.floor(t/recording.dt_s+.000005)-1,-1,frames.length-1);
  const changed=k!==tactileIndex;
  tactileIndex=k;
  if(changed||refresh){
    const phase=phases.find(([end])=>k/100<=end)?.[1]||"retract";
    ui.phase.textContent=phaseNames[phase];
    byId("shell-now").textContent=shellRows[k][0].toFixed(2)+" mm";
    byId("shell-set").textContent=shellRows[k][1].toFixed(2)+" mm";
  }
  if(low!==index || refresh)draw(low,t);
  else if(changed){
    ui.seek.value=k;
    ui.seek.setAttribute("aria-valuetext",fmt(t,2)+"초");
    renderPads(tactileFrames[k]);
    ui.time.textContent=fmt(t,2)+" / "+fmt(clipEnd,2)+" s";
    moveForceCursor(t);moveSpectrumCursor(t/clipEnd);
    const x=clamp(t/clipEnd*500,1,499);
    waveCursor.setAttribute("x1",x);waveCursor.setAttribute("x2",x);
  }
}
function goTo(i){
  const t=i/100;cameraMovie.currentTime=t;displayTime(t,true);
}
function tick(){
  if(!isPlaying)return;
  displayTime(cameraMovie.currentTime);
  rafId=requestAnimationFrame(tick);
}
async function start(){
  if(isPlaying)return;
  if(initialPreview || tactileIndex===tactileFrames.length-1)goTo(0);
  initialPreview=false;
  setPlayState(true);
  try {await cameraMovie.play(); if(isPlaying)tick();}
  catch {pause();}
}
cameraMovie.addEventListener("ended",()=>{displayTime(clipEnd,true);pause();});
ui.play.addEventListener("click",()=>{if(isPlaying)pause();else start();});
ui.listen.addEventListener("click",()=>{
  soundOn=!soundOn;updateListen();
  if(soundOn && !isPlaying)start();
});
ui.seek.addEventListener("input",()=>{initialPreview=false;pause();goTo(Number(ui.seek.value));});
document.querySelectorAll("[data-view]").forEach(button=>button.addEventListener("click",()=>selectCamera(button.dataset.view)));
document.addEventListener("visibilitychange",()=>{ if(document.hidden && isPlaying) pause(); });
async function load() {
  try {
    const response = await fetch("media/monitor/can-sensors/trace.json");
    if (!response.ok) throw new Error("trace");
    recording = await response.json();
    const response100=await fetch("media/monitor/can.json");
    if(!response100.ok)throw new Error("100 Hz");
    const high=await response100.json();movieChannels=high.cameras;phases=high.phases;shellRows=high.shell.rows;
    const yieldSample=Math.ceil(high.shell.yield_s[0]*high.tactile_hz);
    byId("yield-jump").disabled=false;
    byId("yield-jump").addEventListener("click",()=>{pause();initialPreview=false;goTo(yieldSample);});
    tactileFrames=high.rows.map((pads,i)=>{
      const xyz=pads.map(pad=>{
        const f=Array.from({length:77},()=>[0,0,0]);
        pad.forEach(([n,...v])=>f[n-1]=v);
        return f;
      });
      return {t:i/high.tactile_hz,taxels_xyz_N:xyz,taxels_N:xyz.map(p=>p.map(v=>v[2])),
              normal_N:xyz.map(p=>p.reduce((a,v)=>a+v[2],0))};
    });
    frames = recording.frames;
    await Promise.all([
      loadReplayMovie(cameraMovie,"media/monitor/can.mp4"),
      loadThermalRgb("media/monitor/can-sensors/",frames).then(paint=>{paintThermalRgb=paint;}).catch(error=>{
        paintThermalRgb=null;
        document.querySelector('[data-view="thermal_rgb"]').disabled=true;
        console.warn("Thermal RGB unavailable",error);
      }),
    ]);
    if (!frames?.length || !recording.taxel_xy_mm?.length) throw new Error("samples");
    clipEnd = recording.duration_s;
    palette = recording.thermal_palette.map(hex => [1,3,5].map(start=>parseInt(hex.slice(start,start+2),16)));
    document.querySelector(".color-scale i").style.background = "linear-gradient(90deg,"+recording.thermal_palette.join(",")+")";
    renderPads = setupTactilePanel(recording,high.right_to_left); setupWave();
    moveForceCursor = setupForceTimeline(tactileFrames,clipEnd,.01);
    moveSpectrumCursor = setupAudioViews(recording.audio,recording.audio_hz);
    byId("temp-lo").textContent = recording.thermal_Cscale[0]+" °C";
    byId("temp-hi").textContent = recording.thermal_Cscale[1]+" °C";
    byId("run-meta").textContent = "근접 RGB 50 fps · 촉각 100 Hz · 열 4 Hz";
    ui.seek.min=0;ui.seek.max=tactileFrames.length-1;
    if(view==="thermal_rgb" && !paintThermalRgb)selectCamera("close");
    goTo(0);
    const peakFrame = tactileFrames.reduce((best,f,i) => {
      const force = f.normal_N.reduce((a,b)=>a+b,0);
      return force > best.force ? {force,index:i} : best;
    },{force:0,index:0});
    const jump = byId("jump");
    jump.disabled = peakFrame.force===0;
    const padJump = byId("pad-peak-jump");
    padJump.disabled = jump.disabled;
    function showPeak() { pause(); initialPreview=false;goTo(peakFrame.index); }
    jump.addEventListener("click",showPeak);
    padJump.addEventListener("click",showPeak);
    goTo(550);
    ui.play.disabled = ui.listen.disabled = ui.seek.disabled = false;
  } catch (error) {
    byId("run-meta").textContent = "기록 연결 오류";
    ui.error.textContent = "측정 기록을 열 수 없습니다. 네트워크 연결을 확인하거나 아래 JSON 파일을 내려받으세요.";
    ui.error.hidden = false;
    console.error("Sensor replay failed to load", error);
  } finally { ui.console.setAttribute("aria-busy","false"); }
}
setupSkillbookUI(
  selectCamera,
  () => {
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
