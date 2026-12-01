"use strict";

const id = name => document.getElementById(name);
const localNames = new Set(["localhost", "127.0.0.1", "[::1]","::1"]);
const trial=new URLSearchParams(location.search).get("trial")==="check"?"check":"deep";
const embedded = new URLSearchParams(location.search).has("embedded");
const isLocal = localNames.has(location.hostname) && !embedded;
const following=isLocal && new URLSearchParams(location.search).get("follow")==="1";
document.body.classList.toggle("embedded",embedded);
document.body.classList.toggle("following",following);
id("follow-experiment").hidden=!isLocal||following;
if(following)id("sim-image-note").textContent="계측을 켠 실험의 첫 프레임을 기다립니다.";
if(embedded && parent!==window){
  const bench = document.querySelector("main");
  new ResizeObserver(() => {
    parent.postMessage({type:"monitor-height",height:bench.getBoundingClientRect().height}, location.origin);
  }).observe(bench);
}
const phaseNames = {ready:"준비",approach:"접근",close:"턱 닫기",hold:"파지 유지",release:"턱 열기",retract:"후퇴",lift:"들어 올리기",hold_lift:"공중 파지",lower:"내려놓기"};
const axisNames = ["Fx","Fy","Fz"];
let trace, points = [], charts=[], frameIndex=0, peakIndex=0;
let mode=following?"live":"replay", camera="close", liveSnapshot, current, vendorURL="";
let clockId=0, playing=false, nextFrameAt=0, previewStart=false;
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
const transitions = new Map();
let replayRequest=0, requestedFrame=0, replayLoading=false;
const liveCamera = id("sim-image").cloneNode(false);
let liveReady=false, busy=false, statusOnline=false, currentSample=null;
let cursorTask=Promise.resolve(), cursorTimer, pendingCursor=null;
let cursorWritten=null, retryStatusTimer, checkingStatus=false;
id("trial").value=trial;
id("vector-scale").textContent="화살표 투영 · "+(trial==="deep"?18:7)+" mm/N";
id("trial").addEventListener("change",()=>{
  const dest=new URL(location.href);dest.searchParams.set("trial",id("trial").value);location.assign(dest);
});
let referencePacket=null, nativeFrames=[], showLiveVendor=false, tactileView="original";
const pairedCache=new Map();
function picture(url, separateView=false){
  const key = separateView ? "modal:"+url : url;
  if(!pairedCache.has(key)){
    const img=new Image();img.src=url;
    pairedCache.set(key, img.decode().then(() => img).catch(error => {
      pairedCache.delete(key);
      throw error;
    }));
  }
  return pairedCache.get(key);
}
function nativeValues(values){
  ["native-fx","native-fy","native-fz"].forEach((key,axis)=>{
    id(key).textContent=Number.isFinite(values?.[axis])?signed(values[axis],1)+" N":"—";
  });
}
function distributionURL(capture) {
  const slash = capture.image.lastIndexOf("/") + 1;
  return capture.image.slice(0,slash) + "vectors/" + capture.image.slice(slash);
}
function finishTransition(name) {
  const transition = transitions.get(name);
  if (!transition) return;
  transitions.delete(name);
  transition.animation.cancel();
  transition.previous.remove();
  transition.previous.removeAttribute("aria-hidden");
}

function swapImage(name, image, duration=0){
  const previous = id(name);
  if (previous === image) return;
  finishTransition(name);
  image.id = name;
  image.alt = previous.alt;
  image.hidden = false;
  if (!duration || reducedMotion.matches || previous.hidden || !previous.naturalWidth) {
    previous.replaceWith(image);
    return;
  }

  // Keep the previous frame underneath until the decoded frame is fully visible.
  previous.removeAttribute("id");
  previous.setAttribute("aria-hidden", "true");
  previous.after(image);
  const animation = image.animate([{opacity:0},{opacity:1}], {duration, easing:"linear"});
  transitions.set(name, {animation, previous});
  animation.onfinish = () => {
    if (transitions.get(name)?.animation === animation) finishTransition(name);
  };
}

function renderPair(snapshot){
  const capture=mode==="replay"?nativeFrames[frameIndex]:null;
  const live=mode==="live"||showLiveVendor;
  id("paired-view").hidden=live;
  id("enlarge-native").hidden=live||!capture;
  id("tactile-view").hidden=live||!capture;
  id("native-history").hidden=live||!capture;
  id("vector-key").hidden=live||tactileView==="original";
  id("pair-time").textContent=num(snapshot.t)+" s";
  if(capture){
    const cursor = id("history-cursor");
    const x = 500*(capture.t-nativeFrames[0].t)/(nativeFrames.at(-1).t-nativeFrames[0].t);
    cursor.setAttribute("x1",x);
    cursor.setAttribute("x2",x);
  }
  id("vendor-frame").hidden=!live||!vendorURL;
  id("vendor-empty").hidden=!live||Boolean(vendorURL);
  id("vendor-switch").hidden=!isLocal||!vendorURL||mode==="live";
  id("vendor-switch").textContent=live?"동기화 기록 보기":"실시간 원본 앱 보기";
  if(live){
    id("native-label").textContent="가상 보드 · 원본 앱 세션";
    id("native-clock").textContent="수신 시각";
    id("vendor-status").textContent=vendorURL?"로컬 앱":"연결 대기";
    id("vendor-info").textContent="아래 합력은 같은 프레임을 받은 보드 예제의 왼쪽 패드 값입니다. 원본 앱의 그래프는 자체 수신 시계로 그려집니다.";
    showReference();
    return;
  }
  const original = tactileView === "original";
  id("native-label").textContent=original?"왼쪽 패드":"양쪽 패드 · 77점씩";
  id("vendor-status").textContent=original?"원본 앱 기록":"보드 수신 기록";
  id("vendor-info").textContent=original
    ?"PXSR-GEN3가 시뮬레이션 보드에서 받은 왼쪽 패드 화면입니다."
    :"양쪽 패드의 보드 수신값을 각 패드 좌표에 표시했습니다. 아래 합력은 왼쪽 패드 값입니다.";
  id("native-clock").textContent=num(capture?.t)+" s";
  nativeValues(capture?.display_xyz_N);
  const loaded = capture?.forces_N.flat().filter(force => force.some(value => value !== 0)).length;
  id("vector-count").textContent = Number.isFinite(loaded) ? "힘이 걸린 점 "+loaded+"개" : "";
  if(capture && id("native-modal").open)updateLargeTime(capture);
}
id("tactile-view").addEventListener("change",event=>{
  tactileView = event.target.value;
  showReplay(requestedFrame);
});
id("vendor-switch").addEventListener("click",()=>{
  showLiveVendor=!showLiveVendor;
  if(current)renderPair(current);
});
function showReference(){
  if(!current)return;
  id("wire-receipt").hidden=false;
  const liveWire=isLocal && referencePacket?.source_match===true && referencePacket.mode===mode && referencePacket.episode===(mode==="live"?liveSnapshot?.episode:trial) &&
    referencePacket.sequence===(mode==="live"?liveSnapshot?.sequence:frameIndex) && Math.abs(referencePacket.t-current.t)<.0001;
  const capture=mode==="replay"?nativeFrames[frameIndex]:null;
  const archived=capture?.t===current.t && capture.index===frameIndex;
  const packet=liveWire?referencePacket:archived?{...capture,mode:"replay",sequence:frameIndex,source_match:true}:null;
  const same=packet?.source_match===true && packet.mode===mode && Number.isFinite(packet.t)
    && Math.abs(packet.t-current.t)<.0001 && packet.sequence===(mode==="live"?liveSnapshot?.sequence:frameIndex);
  const side=Number(id("side").value),idx=Number(id("taxel").value)-1;
  const xyz=same?packet.forces_N?.[side]?.[idx]:null;
  if(showLiveVendor || mode==="live")nativeValues(liveWire?referencePacket.totals_N?.[0]:null);
  id("wire-state").textContent=same?(liveWire?"가상 보드 수신 확인 · ":"제조사 복호화 기록 · ")+num(packet.t,2)+" s":"선택한 시점의 수신을 기다립니다.";
  id("wire-point").textContent=xyz?(side===0?"왼쪽":"오른쪽")+" #"+(idx+1):"";
  id("wire-forces").textContent=xyz?xyz.map(n=>signed(n,1)).join(" / ")+" N":"";
}
async function pollReference(){
  if(!document.hidden) {
    try {
      const res=await fetch("/api/reference",{cache:"no-store"});
      referencePacket=res.ok?await res.json():null;
    }catch{referencePacket=null;}
    showReference();
  }
  setTimeout(pollReference,400);
}
function queueCursor(i){
  if(!isLocal||!statusOnline||mode!=="replay"||busy)return;
  pendingCursor=i;
  clearTimeout(cursorTimer);
  cursorTimer=setTimeout(()=>{
    cursorTask=cursorTask.then(async()=>{
      if(pendingCursor===null||busy||mode!=="replay")return;
      const next=pendingCursor;pendingCursor=null;
      if(next===cursorWritten)return;
      try{
        await request("/api/frame",{index:next,trial});cursorWritten=next;
        setHidden("frame-note",true);
      }catch(e){
        id("frame-note").textContent="기록 시점의 로컬 브리지 전달 대기 · "+e.message;
        setHidden("frame-note",false);
      }
    });
  },55);
}
function stopCursor(){
  clearTimeout(cursorTimer);pendingCursor=null;cursorWritten=null;
  return cursorTask;
}

function setHidden(name,value){id(name).hidden=value;}
function num(v,n=2){return Number.isFinite(v)?v.toFixed(n):"—";}
function signed(v,n){return (v>0?"+":"")+num(v,n);}
function vec(v){return Array.isArray(v)?v.map(n=>num(n,3)).join(" / "):"—";}
function message(text){id("sim-error").textContent=text;setHidden("sim-error",!text);}
function updateButtons(){
  const live=mode==="live";
  document.querySelectorAll("[data-source]").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.source===mode)));
  id("live-button").disabled=busy||!liveReady;
  const selectedSample=id("sample").value;
  const fresh=liveSnapshot && currentSample!==selectedSample;
  id("sample").disabled=busy;
  id("live-button").textContent=fresh || liveSnapshot?.terminal ? "새 시료 시험 시작" : (liveSnapshot?"로컬 MuJoCo":"로컬 MuJoCo 시작");
  id("sample-note").textContent=fresh?"선택한 시료의 독립 시험을 시작합니다. 현재 로컬 에피소드는 교체됩니다.":"시작할 시료를 고르세요. 로컬 시뮬레이터에서 각 시험을 독립적으로 실행합니다.";
  setHidden("sample-note",!liveReady);
  id("commands").querySelectorAll("select,button[type=submit]").forEach(b=>b.disabled=busy||!live||fresh||Boolean(liveSnapshot?.terminal));
  id("scrub").disabled=id("peak").disabled=busy||!trace||live;
  id("play").disabled=busy||!current||!trace||live;
  document.querySelector('[data-source="replay"]').disabled=busy;
}
function makeDots(){
  const svg=id("dots");
  const root=document.createElementNS("http://www.w3.org/2000/svg","rect");
  Object.entries({x:-15,y:-31.8,width:30,height:35.4,rx:3.2,fill:"#202a23",stroke:"#5b6b56","stroke-width":.3}).forEach(([k,v])=>root.setAttribute(k,v));
  svg.append(root);
  charts=points.map(([x,y],i)=>{
    const dot=document.createElementNS("http://www.w3.org/2000/svg","circle");
    dot.setAttribute("cx",x);dot.setAttribute("cy",-y);dot.dataset.idx=String(i+1);svg.append(dot);return dot;
  });
  svg.addEventListener("click",e=>{
    if(!svg.getScreenCTM())return;
    const q=new DOMPoint(e.clientX,e.clientY).matrixTransform(svg.getScreenCTM().inverse());
    let nearest=-1,best=2.2**2;
    points.forEach(([x,y],i)=>{const d=(x-q.x)**2+(-y-q.y)**2;if(d<best){nearest=i;best=d;}});
    if(nearest>=0){id("taxel").value=nearest+1;inspect();}
  });
}
function inspect(){
  if(!current||!points.length)return;
  showReference();
  const side=Number(id("side").value),taxel=Number(id("taxel").value);
  if(!Number.isInteger(taxel)||taxel<1||taxel>77) {
    id("sample-id").textContent="1부터 77까지의 측정점 번호를 입력하세요.";id("axis-rows").replaceChildren();return;
  }
  const i=taxel-1, forces=current.taxels_xyz_N?.[side]?.[i], normal=current.taxels_N?.[side];
  charts.forEach((dot,k)=>{
    const value=normal?.[k]??0, fraction=Math.max(0,Math.min(1,value/2));
    const rgb=[49+157*fraction,60+195*fraction,53+64*fraction].map(Math.round);
    dot.setAttribute("r",String(.54+.61*Math.sqrt(fraction)));
    dot.setAttribute("fill","rgb("+rgb.join(",")+")");
    dot.setAttribute("stroke",k===i?"#fbffce":"#546254");dot.setAttribute("stroke-width",k===i?.31:.08);
  });
  id("sample-id").textContent=(side===0?"왼쪽":"오른쪽")+" 패드 · 점 #"+taxel+" · "+num(current.t,2)+" s";
  id("selected-xyz").textContent="XYZ "+points[i].map(n=>num(n,1)).join(" / ")+" mm";
  const tbody=id("axis-rows");tbody.replaceChildren();
  axisNames.forEach((axis,index)=>{
    const n=forces?.[index],has=Number.isFinite(n);
    // Use nearest 0.1 N (ties to even) before packing signed/unsigned 8-bit fields.
    const scaled=has?n*10:0, floor=Math.floor(scaled),half=scaled-floor;
    const nearest=Math.abs(half-.5)<1e-10?(floor%2===0?floor:floor+1):Math.round(scaled);
    const count=Math.max(index===2?0:-128,Math.min(index===2?255:127,nearest));
    const row=document.createElement("tr");
    for(const value of [axis,has?signed(n,3):"—",has?signed(count/10,1):"—",has?"0x"+(count&255).toString(16).toUpperCase().padStart(2,"0"):"—"]){
      const td=document.createElement("td");td.textContent=value;row.append(td);
    }
    tbody.append(row);
  });
}
function draw(snapshot){
  current=snapshot;const live=mode==="live";
  const channels = snapshot.sensors || snapshot;
  if(!channels[camera] && camera==="close")camera="rgb_left";
  const img=channels[camera];
  document.querySelectorAll("[data-cam]").forEach(button=>{
    button.hidden=button.dataset.cam==="close"&&!channels.close;
    button.setAttribute("aria-pressed",String(button.dataset.cam===camera));
  });
  id("camera-menu").querySelector('[value="close"]').hidden=!channels.close;
  id("camera-menu").value=camera;
  if(live && img){
    if(liveCamera.getAttribute("src")!==img)liveCamera.src=img;
    swapImage("sim-image",liveCamera);
  }
  setHidden("depth-key",camera!=="depth");
  if(camera==="depth")id("depth-key").textContent=live?"손목 깊이 · 표시 범위 0.195–2.000 m · 검은색은 무효 픽셀":"손목 깊이 · 표시 범위 0.195–0.700 m · 짙은 회색은 무효 픽셀";
  setHidden("sim-image",!img);setHidden("sim-image-note",Boolean(img));
  if(!img)id("sim-image-note").textContent="이 프레임에 해당 카메라 영상이 없습니다.";
  id("sim-clock").textContent=num(snapshot.t,2)+" s";
  id("sim-source").textContent=live?(following?"실험 관측":"로컬 MuJoCo"):"시뮬레이션 기록";
  id("sum-left").textContent=num(snapshot.normal_N?.[0])+" N";id("sum-right").textContent=num(snapshot.normal_N?.[1])+" N";
  id("step-label").textContent=live?"로컬 명령":"점검 동작";
  id("step-number").textContent=live?(snapshot.terminal?"종료":"#"+String(snapshot.sequence??0)):(phaseNames[snapshot.phase]||snapshot.phase||"—");
  id("sim-note").textContent=live?"수동 스킬 실행 · 시뮬레이션 시각 "+num(snapshot.t,3)+" s. 실제 로봇 구동과 API 호출은 이 패널의 기능 범위 밖입니다.":num(trace.duration_s)+"초 기록 · 두 화면은 같은 시뮬레이션 프레임에 대응합니다.";
  if(live){
    id("feedback").textContent=JSON.stringify({source:snapshot.source,ee_m:snapshot.robot?.ee_m,gripper_gap_mm:snapshot.robot?.gripper_gap_mm,feedback:snapshot.feedback??{},terminal:snapshot.terminal},null,2);
  }else {
    id("scrub").value=String(frameIndex);
    id("scrub").setAttribute("aria-valuetext", num(snapshot.t)+"초");
  }
  renderPair(snapshot);operatorDraw(live?snapshot.operator:null);setHidden("playback",live);setHidden("commands",!live||following);inspect();updateButtons();
}
function operatorDraw(data){
  setHidden("operator",!data);
  if(!data)return;
  const photo=id("op-thermal");photo.hidden=!data.thermal_image;
  if(data.thermal_image)photo.src=data.thermal_image;
  id("op-thermal-time").textContent=Number.isFinite(data.thermal_t_s)?num(data.thermal_t_s,3)+" s":"";
  id("op-temp").textContent=Array.isArray(data.thermal_range_C)?data.thermal_range_C.map(t=>num(t,1)).join("–")+" °C":"최근 열화상 대기";
  id("op-level").textContent=num(data.audio_rms_dbfs,1)+" dBFS";
  const path=document.createElementNS("http://www.w3.org/2000/svg","path");
  const bins=data.waveform||[];
  path.setAttribute("d",bins.map((v,i)=>{
    const height=Math.min(1,Math.max(0,Math.abs(v)))*29;
    return "M"+(200*(i+.5)/bins.length).toFixed(2)+" "+(30-height).toFixed(2)+"v"+(height*2).toFixed(2);
  }).join(""));
  path.setAttribute("stroke","#a3d882");path.setAttribute("stroke-width","2.5");id("op-wave").replaceChildren(path);
  const shell=id("op-shell");shell.replaceChildren();
  if(!data.shell){
    shell.textContent="이 시료에는 캔 외피 변형 모델이 적용되지 않습니다.";return;
  }
  for(let side=0;side<data.shell.indent_mm.length;side++){
    const section=document.createElement("div");const title=document.createElement("b");
    title.textContent="캔 "+(side+1);const reading=document.createElement("span");
    reading.textContent="순간 "+num(data.shell.indent_mm[side])+" mm · 잔류 "+num(data.shell.residual_mm?.[side])+" mm";
    section.append(title,reading);
    if(Array.isArray(data.shell.temperature_rise_mK)&&Array.isArray(data.shell.plastic_heat_mJ)){
      const estimate=document.createElement("small");estimate.className="op-heat";
      estimate.textContent="소성 발열 모델 · 눌린 구간의 최대 온도 상승 "+num(data.shell.temperature_rise_mK[side],4)+" mK · 누적 발생 열량 "+num(data.shell.plastic_heat_mJ[side],4)+" mJ";
      section.append(estimate);
    }
    if(Array.isArray(data.shell.sectors_mm?.[side])){
      const strip=document.createElement("div");strip.className="op-sectors";
      for(const [n,depth] of data.shell.sectors_mm[side].entries()){
        const cell=document.createElement("i");cell.title=(n+1)+"구간 · "+num(depth,3)+" mm";
        cell.textContent=num(depth,1);
        if(depth>0)cell.classList.add("loaded");
        strip.append(cell);
      }
      strip.setAttribute("aria-label","원주 구간별 변형 깊이(mm)");section.append(strip);
    }
    shell.append(section);
  }
}
function prefetchCamera(view) {
  trace.frames.forEach(frame => {
    const url = frame[view] || frame.rgb_left;
    if (url) picture(url).catch(() => {});
  });
}

async function showReplay(index) {
  if (!trace?.frames.length) return;
  const ticket = ++replayRequest;
  requestedFrame = Math.max(0, Math.min(trace.frames.length - 1, index));
  const next = requestedFrame;
  const scheduledAt = nextFrameAt;
  const snapshot = trace.frames[next];
  const capture = nativeFrames[next];
  const originalView = tactileView === "original";
  replayLoading = true;
  try {
    const [cameraImage, sensorImage] = await Promise.all([
      picture(snapshot[camera] || snapshot.rgb_left), picture(originalView ? capture.image : distributionURL(capture))
    ]);
    if (ticket !== replayRequest) return;

    const original = id("native-modal").open ? await picture(capture.image,true) : null;
    if (ticket !== replayRequest) return;

    // Use the same transition for the two decoded views of this recorded instant.
    const fade = playing && next === frameIndex + 1 ? 150 : 0;
    swapImage("sim-image", cameraImage, fade);
    swapImage("paired-image", sensorImage, fade);
    id("paired-image").alt = originalView
      ? "선택 시점의 PaXini PXSR-GEN3 원본 소프트웨어 화면"
      : "양쪽 패드의 점별 3축 힘. 연두색은 왼쪽, 하늘색은 오른쪽 패드";
    if (original && id("native-modal").open) {
      swapImage("native-large-image", original, fade);
      id("modal-note").textContent = "";
    }
    id("paired-caption").textContent = "";
    mode = "replay";
    frameIndex = next;
    draw(snapshot);
    queueCursor(next);
    const followingFrame = trace.frames[next + 1];
    const now = performance.now();
    const frameStart = fade ? Math.max(now - 20, scheduledAt) : now;
    nextFrameAt = followingFrame ? frameStart + (followingFrame.t - snapshot.t) * 1000 : 0;
    movePlayhead(0);
    message("");
  } catch {
    if (ticket !== replayRequest) return;
    requestedFrame = frameIndex;
    id("scrub").value = frameIndex;
    id("modal-seek").value = frameIndex;
    pause();
    message("이 시점의 영상 쌍을 읽지 못했습니다. 시점을 다시 선택하면 재시도합니다.");
  } finally {
    if (ticket === replayRequest) replayLoading = false;
  }
}

function cancelReplayRequest() {
  replayRequest++;
  replayLoading = false;
  requestedFrame = frameIndex;
}
function movePlayhead(progress) {
  const value = (frameIndex + progress) / Math.max(1, trace.frames.length - 1);
  id("scrub").parentElement.style.setProperty("--replay-progress", value);
}

function pause() {
  cancelAnimationFrame(clockId);
  if (playing && replayLoading) cancelReplayRequest();
  playing = false;
  delete id("playback").dataset.playing;
  for (const name of transitions.keys()) finishTransition(name);
  id("play").textContent = id("modal-play").textContent = "재생";
  id("play").setAttribute("aria-label", previewStart ? "처음부터 재생" : "재생");
}
function tick(now) {
  if (!playing || mode !== "replay") return;
  const next = trace.frames[frameIndex + 1];
  if (next && !reducedMotion.matches) {
    const ms = (next.t - current.t) * 1000;
    movePlayhead(Math.max(0, Math.min(.99, 1 - (nextFrameAt - now) / ms)));
  }
  if (!replayLoading && now >= nextFrameAt) {
    if (!next) {
      pause();
      return;
    }
    showReplay(frameIndex + 1);
  }
  clockId = requestAnimationFrame(tick);
}
id("play").addEventListener("click",()=>{
  if (playing) { pause(); return; }
  if (!trace || !current || mode !== "replay") return;
  const fromBeginning = previewStart || frameIndex === trace.frames.length - 1;
  previewStart = false;
  playing = true;
  id("playback").dataset.playing = "";
  id("play").setAttribute("aria-label","일시정지");
  id("play").textContent = id("modal-play").textContent = "일시정지";
  if (fromBeginning && !replayLoading) {
    nextFrameAt = Infinity;
    showReplay(0);
  } else nextFrameAt = performance.now() + (trace.frames[frameIndex + 1]?.t - current.t || 0) * 1000;
  clockId = requestAnimationFrame(tick);
});
function seekReplay(index) {
  previewStart = false;
  pause();
  showReplay(index);
}
id("peak").addEventListener("click",()=>seekReplay(peakIndex));
id("scrub").addEventListener("input",()=>seekReplay(Number(id("scrub").value)));
id("side").addEventListener("change",inspect);id("taxel").addEventListener("input",inspect);
function switchCamera(view) {
  camera = view;
  if (mode === "replay" && current) {
    showReplay(requestedFrame);
    prefetchCamera(view);
  } else if (current) draw(current);
}
document.querySelectorAll("[data-cam]").forEach(button => {
  button.addEventListener("click", () => switchCamera(button.dataset.cam));
});
id("camera-menu").addEventListener("change", event => switchCamera(event.target.value));
document.querySelector('[data-source="replay"]').addEventListener("click",()=>{pause();message("");showReplay(frameIndex);});
document.addEventListener("visibilitychange",()=>{if(document.hidden)pause();});

function skillFields(reset=false){
  const move=id("skill").value==="move",grip=id("skill").value==="set_grip";
  setHidden("move-fields",!move);setHidden("grip-field",!grip);
  ["mx","my","mz"].forEach((key,i)=>{
    const input=id(key);input.disabled=!move||busy;if(reset&&liveSnapshot?.robot?.ee_m)input.value=liveSnapshot.robot.ee_m[i].toFixed(4);
  });
  id("gap").disabled=!grip||busy;
  if(reset&&Number.isFinite(liveSnapshot?.robot?.gripper_gap_mm)) id("gap").value=liveSnapshot.robot.gripper_gap_mm.toFixed(3);
}
id("skill").addEventListener("change",()=>skillFields(true));
id("sample").addEventListener("change",updateButtons);
async function request(path,body) {
  const r=await fetch(path,{method:body?"POST":"GET",cache:"no-store",headers:body?{"Content-Type":"application/json"}:{},body:body?JSON.stringify(body):undefined});
  let result;try{result=await r.json();}catch{throw new Error("촉각 모니터 서버의 응답 형식을 확인해주세요.");}
  if(!r.ok||result.error)throw new Error(typeof result.error==="string"?result.error:"요청 실패 ("+r.status+")");
  return result;
}
async function send(path,body) {
  if(busy||!isLocal||!liveReady)return;
  busy=true;pause();cancelReplayRequest();message("");updateButtons();skillFields();
  try {
    await stopCursor();
    const result=await request(path,body);
    if(!Number.isFinite(result.t)||!Array.isArray(result.taxels_xyz_N))throw new Error("시뮬레이션 스냅샷이 불완전합니다.");
    liveSnapshot=result;if(path==="/api/start")currentSample=body.sample;mode="live";setHidden("frame-note",true);draw(result);
  }catch(e){message("로컬 요청 결과 · "+e.message);}
  finally{busy=false;updateButtons();skillFields(true);}
}
id("live-button").addEventListener("click",async()=>{
  if(liveSnapshot&&!liveSnapshot.terminal && currentSample===id("sample").value){
    pause();cancelReplayRequest();message("");mode="live";busy=true;updateButtons();
    await stopCursor();busy=false;draw(liveSnapshot);skillFields(true);
    id("frame-note").textContent="마지막 로컬 스냅샷을 다시 표시했습니다. 새 스킬을 실행하면 브리지 입력이 갱신됩니다.";
    setHidden("frame-note",false);
  }
  else send("/api/start",{sample:id("sample").value});
});
id("commands").addEventListener("submit",e=>{
  e.preventDefault();if(mode!=="live"||liveSnapshot?.terminal||currentSample!==id("sample").value)return;
  const skill=id("skill").value, cmd={skill};
  if(skill==="move")cmd.xyz_m=["mx","my","mz"].map(key=>id(key).valueAsNumber);
  if(skill==="set_grip")cmd.gap_mm=id("gap").valueAsNumber;
  send("/api/step",cmd);
});
function validVendor(value){
  if(typeof value!=="string"||!value.trim())return "";
  try{const url=new URL(value,location.href);return localNames.has(url.hostname)&&["http:","https:"].includes(url.protocol)?url.href:"";}catch{return "";}
}
function mountVendor(url) {
  const iframe=id("vendor-frame");
  if(url!==vendorURL){
    vendorURL=url;
    if(url){iframe.src=url;id("vendor-tab").href=url;}
    else {iframe.removeAttribute("src");id("vendor-tab").removeAttribute("href");}
  }
  setHidden("vendor-tab",!url);
  if(current)renderPair(current);
}
async function checkStatus(){
  if(!isLocal||checkingStatus)return;
  clearTimeout(retryStatusTimer);checkingStatus=true;id("check-vendor").disabled=true;
  try{
    const result=await request("/api/status");statusOnline=true;liveReady=result.live===true;
    if(mode==="replay"&&current)queueCursor(frameIndex);
    if(result.vendor?.available){
      const url=validVendor(result.vendor.url);
      if(!url)throw new Error("제조사 창의 로컬 주소를 확인해주세요.");
      mountVendor(url);
    }else{
      mountVendor("");id("vendor-title").textContent="제조사 세션 연결 대기";
      id("vendor-desc").textContent="PXSR-GEN3를 제공하는 로컬 세션을 시작한 뒤 연결을 다시 확인하세요. MuJoCo 기록은 왼쪽에서 볼 수 있습니다.";
    }
  }catch(e){
    statusOnline=false;liveReady=false;mountVendor("");id("vendor-title").textContent="로컬 촉각 모니터 서버 연결 대기";
    id("vendor-desc").textContent="촉각 모니터 서버를 시작하고 연결을 다시 확인하세요. "+e.message;
  }finally{
    setHidden("live-button",!liveReady);setHidden("sample-control",!liveReady);id("check-vendor").disabled=false;checkingStatus=false;updateButtons();
    if(!vendorURL && !document.hidden)retryStatusTimer=setTimeout(checkStatus,5000);
  }
}
id("check-vendor").addEventListener("click",checkStatus);
document.addEventListener("visibilitychange",()=>{
  if(document.hidden)clearTimeout(retryStatusTimer);
  else if(isLocal&&!vendorURL)checkStatus();
});
if(isLocal){
  setHidden("check-vendor",false);
  id("vendor-title").textContent="로컬 제조사 세션을 확인합니다";checkStatus();
}
async function loadReplay() {
  try{
    const [simResponse, nativeResponse] = await Promise.all([
      fetch(trial==="deep"?"media/grasp/trace.json":"media/trace.json"),
      fetch(trial==="deep"?"media/grasp/pxsr/index.json":"media/pxsr-replay/index.json")
    ]);
    if (!simResponse.ok || !nativeResponse.ok) throw new Error("시연 기록을 읽지 못했습니다.");
    const [simTrace, nativeTrace] = await Promise.all([simResponse.json(),nativeResponse.json()]);
    if (!simTrace.frames?.length || simTrace.taxel_xyz_mm?.length!==77) throw new Error("측정 기록 구조");
    if (nativeTrace.frames?.length!==simTrace.frames.length ||
        nativeTrace.frames.some((f,i)=>i!==f.index || f.t!==simTrace.frames[i].t || !f.image))
      throw new Error("시뮬레이터와 원본 앱의 시점이 다릅니다.");
    trace=simTrace;
    points=trace.taxel_xyz_mm;
    nativeFrames=nativeTrace.frames;
    buildHistory(nativeFrames);
    peakIndex=trace.frames.reduce((best,f,i,fs)=>f.normal_N.reduce((a,b)=>a+b,0)>fs[best].normal_N.reduce((a,b)=>a+b,0)?i:best,0);
    makeDots();
    id("scrub").max = id("modal-seek").max = String(trace.frames.length-1);
    if(mode==="replay"){
      const query=new URLSearchParams(location.search), initial=query.get("frame");
      previewStart = initial === null;
      if (previewStart) id("play").setAttribute("aria-label","처음부터 재생");
      await showReplay(initial!==null && /^\d+$/.test(initial)?Number(initial):peakIndex);
      updateButtons();
      if(current && !embedded && query.get("zoom")==="1")id("enlarge-native").click();
    }else if(current)inspect();
    if (mode === "replay") {
      prefetchCamera(camera);
      nativeFrames.forEach(capture => {
        picture(capture.image).catch(() => {});
        picture(distributionURL(capture)).catch(() => {});
      });
    }
  }catch(e){message("기록을 불러올 수 없습니다 · "+e.message);}
}
loadReplay();
if(isLocal)pollReference();

async function followExperiment(){
  try {
    if(!document.hidden){
      const response=await fetch("/api/experiment",{cache:"no-store"});
      if(!response.ok)throw new Error(String(response.status));
      const frame=await response.json();
      if(frame && (frame.episode!==liveSnapshot?.episode || frame.sequence!==liveSnapshot?.sequence)){
        liveSnapshot=frame;mode="live";draw(frame);message("");
        id("sim-note").textContent=(frame.terminal?"종료한 실험 · ":"")+frame.episode+" · 의사결정 "+frame.sequence+" · MuJoCo "+num(frame.t,3)+" s";
      }
    }
  }catch(e){message("실험 관측 연결 대기 · "+e.message);}
  setTimeout(followExperiment,350);
}
if(following)followExperiment();

function buildHistory(frames){
  const svg=id("history-lines"), ns="http://www.w3.org/2000/svg";
  const values=frames.flatMap(f=>f.display_xyz_N);
  const low=Math.min(0,Math.floor(Math.min(...values))),high=Math.max(1,Math.ceil(Math.max(...values)));
  const start=frames[0].t,span=frames.at(-1).t-start;
  const px=t=>500*(t-start)/span,py=n=>64-62*(n-low)/(high-low);
  svg.replaceChildren();
  for(const [axis,color] of ["#81bed0","#d8ae77","#b3ee66"].entries()){
    const line=document.createElementNS(ns,"path");
    const d=frames.map((f,i)=>(i?"H"+px(f.t)+"V":"M"+px(f.t)+" ")+py(f.display_xyz_N[axis])).join(" ");
    line.setAttribute("d",d);line.setAttribute("fill","none");line.setAttribute("stroke",color);line.setAttribute("stroke-width","1.7");
    svg.append(line);
  }
  id("history-scale").textContent=num(start)+"–"+num(frames.at(-1).t)+" s  ·  "+low+"–"+high+" N  ·  표시 기록 4 Hz";
}
function updateLargeTime(capture){
  id("modal-time").textContent = num(capture.t) + " s";
  id("modal-seek").value = capture.index;
  id("modal-seek").setAttribute("aria-valuetext", num(capture.t)+"초");
  id("modal-play").textContent = id("play").textContent;
}
id("enlarge-native").addEventListener("click",async ()=>{
  if(embedded){window.open("bench.html?trial="+trial+"&frame="+frameIndex+"&zoom=1","_blank","noopener");return;}
  pause();
  const capture = nativeFrames[frameIndex];
  const modal = id("native-modal");
  modal.showModal();
  id("modal-note").textContent = "";
  updateLargeTime(capture);
  try {
    const image = await picture(capture.image,true);
    if (modal.open && capture.index === frameIndex) swapImage("native-large-image",image);
  } catch {
    id("modal-note").textContent = "PaXini 원본 화면을 불러오지 못했습니다. 시점을 다시 선택하세요.";
  }
});
id("close-native").addEventListener("click",()=>id("native-modal").close());
id("modal-seek").addEventListener("input",()=>seekReplay(Number(id("modal-seek").value)));
id("modal-play").addEventListener("click",()=>id("play").click());
