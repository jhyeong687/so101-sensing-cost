"use strict";

const id = name => document.getElementById(name);
const localNames = new Set(["localhost", "127.0.0.1", "[::1]","::1"]);
const queryParams=new URLSearchParams(location.search);
const referenceMode=["reference","zoom"].some(key=>queryParams.get(key)==="1");
const requestedTrial=queryParams.get("trial");
const trials=referenceMode?["deep","check"]:["can","vial","deep","check"];
const trial=trials.includes(requestedTrial)?requestedTrial:trials[0];
const arrowScale={can:14,vial:14,deep:18,check:7}[trial];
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
const phaseNames = {ready:"준비",approach:"접근",close:"턱 닫기",hold:"파지 유지",release:"턱 열기",retract:"후퇴",lift:"들어 올리기",hold_lift:"공중 파지",lower:"내려놓기",gentle_close:"가볍게 잡기",strong_close:"더 단단히 잡기",ease:"힘 풀기"};
const axisNames = ["Fx","Fy","Fz"];
let trace, points = [], charts=[], frameIndex=-1;
let mode=following?"live":"replay", camera="close", liveSnapshot, current, vendorURL="";
let clockId=0, playing=false, previewStart=false;
const movie=id("motion");
let stream, totals, drawField, sampleIndex=-1, peakSample=0, rightFrames=[];
let replayGeneration=0, liveTotals=[], liveHistory=null;

let liveReady=false, busy=false, statusOnline=false, currentSample=null;
let cursorTask=Promise.resolve(), cursorTimer, pendingCursor=null;
let cursorWritten=null, retryStatusTimer, checkingStatus=false;
id("trial").value=trial;
if(referenceMode)id("trial").querySelectorAll('[value="vial"],[value="can"]').forEach(option=>option.remove());
if(!referenceMode)id("tactile-view").querySelectorAll('option[value="pair"],option[value="original"],option[value="right"]').forEach(option=>option.remove());
id("vector-scale").textContent="화살표 투영 · "+arrowScale+" mm/N";
id("trial").addEventListener("change",()=>{
  const dest=new URL(location.href);dest.searchParams.set("trial",id("trial").value);location.assign(dest);
});
let referencePacket=null, nativeFrames=[], showLiveVendor=false, tactileView="distribution";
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
function archive(side) {
  return (side ? rightFrames : nativeFrames)[frameIndex];
}
function archivedPicture(node, capture) {
  if (!capture) {
    node.hidden=true;
    node.dataset.source="";
    return;
  }
  if (node.dataset.source===capture.image) return;
  node.dataset.source=capture.image;
  picture(capture.image).then(img=>{
    if(node.dataset.source===capture.image){ node.src=img.src; node.hidden=false; }
  }).catch(()=>{if(node.dataset.source===capture.image){node.hidden=true;node.dataset.source="";}});
}
function renderPair(snapshot){
  const live=mode==="live", original=["pair","original","right"].includes(tactileView), app=showLiveVendor && !!vendorURL;
  const showArchive=!live && original && !app;
  const side=tactileView==="right"?1:0;
  const capture=archive(side);
  const both=showArchive && tactileView==="pair";
  id("archive-pair").hidden=!both;
  id("paired-view").hidden=!showArchive||both;
  if(both){
    archivedPicture(id("archive-left"),archive(0));
    archivedPicture(id("archive-right"),archive(1));
  }
  id("bench-orientation-label").hidden=showArchive||app;
  id("force-field").toggleAttribute("hidden",showArchive||app);
  id("native-history").hidden=live && !liveHistory;
  id("tactile-view").hidden=live||app;
  id("enlarge-native").hidden=live||!capture||app;
  id("vendor-frame").hidden=!app;
  id("vendor-empty").hidden=!app||Boolean(vendorURL);
  id("vendor-switch").hidden=!referenceMode||!isLocal||!vendorURL;
  id("vendor-switch").textContent=app?"양쪽 접촉력 보기":"실시간 원본 앱 보기";
  id("native-label").textContent=tactileView==="solver" && !live?"솔버 접촉점":both?"양쪽 원본 · 4 Hz":showArchive?(side?"오른쪽 패드":"왼쪽 패드"):"양쪽 77점";
  id("vendor-status").textContent=app?"로컬 원본 앱":showArchive?"제조사 앱 캡처":"MuJoCo 접촉력";
  id("vendor-info").textContent=app?"원본 앱은 가상 포트를 수신한 시각으로 그립니다.":showArchive?"표시한 시각에 가상 보드로 전달한 프레임의 원본 앱 캡처입니다.":"각 패드에 작용하는 힘입니다. Fz는 안쪽으로 눌리는 방향이 양수입니다.";
  id("vector-key").hidden=showArchive||app;
  id("native-clock").textContent=showArchive?(capture?num(capture.t)+" s":"첫 캡처 대기"):num(snapshot.t)+" s";
  id("pair-time").textContent=num(snapshot.t)+" s";
  if(showArchive && !both) {
    archivedPicture(id("paired-image"),capture);
    id("paired-caption").textContent=capture?"":"첫 원본 캡처 0.25 s";
  }
  const values=live?liveTotals:totals[sampleIndex];
  for(const [axis,key] of ["native-fx","native-fy","native-fz"].entries()) {
    const node=id(key);
    node.previousElementSibling.textContent=axisNames[axis]+(showArchive&&!both?"":" · 좌 / 우");
    node.textContent=both?(capture?[archive(0),archive(1)].map(c=>signed(c.display_xyz_N[axis],1)).join(" / ")+" N":"—"):showArchive?(capture?signed(capture.display_xyz_N[axis],1)+" N":"—"):
      values?.length===2?values.map(v=>signed(v[axis],2)).join(" / ")+" N":"—";
  }
  if(id("native-modal").open) updateModal();
}
id("tactile-view").addEventListener("change",event=>{
  tactileView=event.target.value;
  if(current && mode==="replay")renderTime(current.t,true);
});
id("vendor-switch").addEventListener("click",()=>{
  showLiveVendor=!showLiveVendor;
  if(current)renderPair(current);
});
function rebuildField() {
  const field=id("force-field");
  field.replaceChildren();
  const mounting=id("bench-orientation").value==="mounted"?stream.right_to_left:null;
  drawField=makeForceField(field,points,arrowScale,mounting);
}
id("bench-orientation").addEventListener("change",()=>{
  if(!stream)return;
  rebuildField();
  if(mode==="replay")renderTime(current.t,true);
  else if(current)draw(current);
});
function showReference(){
  if(!current||!referenceMode)return;
  id("wire-receipt").hidden=false;
  const liveWire=isLocal && referencePacket?.source_match===true && referencePacket.mode===mode && referencePacket.episode===(mode==="live"?liveSnapshot?.episode:trial) &&
    referencePacket.sequence===(mode==="live"?liveSnapshot?.sequence:sampleIndex) && Math.abs(referencePacket.t-current.t)<.0001;
  const capture=mode==="replay"?nativeFrames[frameIndex]:null;
  const archived=capture && capture.index===frameIndex;
  const packet=liveWire?referencePacket:archived?{...capture,mode:"replay",sequence:frameIndex,source_match:true}:null;
  const same=packet?.source_match===true && packet.mode===mode && Number.isFinite(packet.t)
    && Math.abs(packet.t-current.t)<.0001 && packet.sequence===(mode==="live"?liveSnapshot?.sequence:(liveWire?sampleIndex:frameIndex));
  const side=Number(id("side").value),idx=Number(id("taxel").value)-1;
  const xyz=same?packet.forces_N?.[side]?.[idx]:null;

  id("wire-state").textContent=same?(liveWire?"가상 보드 수신 확인 · ":"제조사 복호화 기록 · ")+num(packet.t,2)+" s":(mode==="replay"?"보드 원본 대조는 0.25초마다 기록했습니다.":"선택한 시점의 수신을 기다립니다.");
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
  if(!referenceMode||!isLocal||!statusOnline||mode!=="replay"||busy)return;
  pendingCursor=i;
  clearTimeout(cursorTimer);
  cursorTimer=setTimeout(()=>{
    cursorTask=cursorTask.then(async()=>{
      if(pendingCursor===null||busy||mode!=="replay")return;
      const next=pendingCursor;pendingCursor=null;
      if(next===cursorWritten)return;
      try{
        await request("/api/frame",{sample:next,trial});cursorWritten=next;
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
  id("play").disabled=busy||!current||!stream||live;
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
  if(embedded)return;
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
  if(live && img)id("sim-image").src=img;
  id("atlas-clip").hidden=live;
  setHidden("depth-key",camera!=="depth");
  if(camera==="depth")id("depth-key").textContent=live?"손목 깊이 · 표시 범위 0.195–2.000 m · 검은색은 무효 픽셀":"손목 깊이 · 표시 범위 0.195–0.700 m · 짙은 회색은 무효 픽셀";
  setHidden("sim-image",!live||!img);setHidden("sim-image-note",Boolean(img));
  if(!img)id("sim-image-note").textContent="이 프레임에 해당 카메라 영상이 없습니다.";
  id("sim-clock").textContent=num(snapshot.t,2)+" s";
  id("sim-source").textContent=live?(following?"실험 관측":"로컬 MuJoCo"):"시뮬레이션 기록";
  id("sum-left").textContent=num(snapshot.normal_N?.[0])+" N";id("sum-right").textContent=num(snapshot.normal_N?.[1])+" N";
  id("step-label").textContent=live?"로컬 명령":"점검 동작";
  id("step-number").textContent=live?(snapshot.terminal?"종료":"#"+String(snapshot.sequence??0)):(phaseNames[snapshot.phase]||snapshot.phase||"—");
  id("sim-note").textContent=live?"수동 스킬 실행 · 시뮬레이션 시각 "+num(snapshot.t,3)+" s. 실제 로봇 구동과 API 호출은 이 패널의 기능 범위 밖입니다.":"카메라 50 Hz · 촉각 100 Hz · 같은 MuJoCo 시계";
  if(live){
    const sparse=snapshot.taxels_xyz_N.map(pad=>pad.flatMap((f,i)=>f.some(v=>v!==0)?[[i+1,...f]]:[]));
    liveTotals=forceTotals(sparse);
    if(liveHistory?.episode!==snapshot.episode)liveHistory=null;
    if(snapshot.tactile_segment?.length){
      const segment=snapshot.tactile_segment;
      liveHistory={episode:snapshot.episode,samples:segment};
    }
    if(liveHistory){
      const segment=liveHistory.samples;
      setHistory(segment.map(v=>v.xyz_N),segment[0].t,segment.at(-1).t);
      updateHistory(segment.length-1,segment.at(-1).t,segment.at(-1).xyz_N);
    }
    id("vector-scale").textContent="패드 측정점 추정 · "+arrowScale+" mm/N";
    id("vector-count").textContent="하중점 좌 "+sparse[0].length+" · 우 "+sparse[1].length;
    if(drawField)drawField(sparse,liveTotals);
    id("feedback").textContent=JSON.stringify({source:snapshot.source,ee_m:snapshot.robot?.ee_m,gripper_gap_mm:snapshot.robot?.gripper_gap_mm,feedback:snapshot.feedback??{},terminal:snapshot.terminal},null,2);
  }else {
    id("scrub").value=String(sampleIndex);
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
function selectMovieCamera() {
  const k=stream.cameras.indexOf(camera);
  movie.style.transform="translate("+(-(k%3)*100/3)+"%,"+(-Math.floor(k/3)*50)+"%)";
  id("camera-menu").value=camera;
  document.querySelectorAll("[data-cam]").forEach(b=>{
    b.hidden=false;b.setAttribute("aria-pressed",String(b.dataset.cam===camera));
  });
  id("camera-menu").querySelector('[value="close"]').hidden=false;
  setHidden("depth-key",camera!=="depth");
  if(camera==="depth")id("depth-key").textContent="손목 깊이 · 0.195–0.700 m · 짙은 회색은 무효 픽셀";
}

function renderTime(seconds,force=false) {
  if(!stream || mode!=="replay")return;
  const i=Math.min(stream.rows.length-1,Math.max(0,Math.floor((seconds+0.0000011)*stream.tactile_hz)));
  if(i===sampleIndex && !force)return;
  sampleIndex=i;
  const t=i/stream.tactile_hz, pads=stream.rows[i];
  const oldFrame=frameIndex;
  frameIndex=Math.min(nativeFrames.length-1,Math.floor(t/trace.dt_s+1e-8)-1);
  const dense=pads.map(pad=>{
    const values=Array.from({length:points.length},()=>[0,0,0]);
    for(const [point,...xyz] of pad)values[point-1]=xyz;
    return values;
  });
  current={t,taxels_xyz_N:dense,taxels_N:dense.map(side=>side.map(v=>v[2])),normal_N:totals[i].map(v=>v[2])};
  const solver=tactileView==="solver", display=solver?stream.solver_contacts[i]:pads;
  drawField(display,totals[i],solver);
  const gain=arrowScale/(solver?2:1);
  id("vector-scale").textContent=(solver?"솔버 접촉점":"패드 측정점 추정")+" · "+gain+" mm/N";
  id("sum-left").textContent=num(totals[i][0][2])+" N";
  id("sum-right").textContent=num(totals[i][1][2])+" N";
  const boundaries=stream.phases||(trial!=="check"?[[1.35,"approach"],[2,"close"],[2.15,"hold"],[2.8,"lift"],[3.25,"hold_lift"],[3.9,"lower"],[4,"hold"],[4.6,"release"]]:[[.25,"ready"],[1.35,"approach"],[2.05,"close"],[3,"hold"],[3.75,"release"]]);
  const phase=boundaries.find(([end])=>t<=end)?.[1]||"retract";
  id("step-number").textContent=phaseNames[phase]||"준비";
  if(stream.shell)id("sim-note").textContent="캔 외피 · 순간 변형 "+num(stream.shell.rows[i][0])+" mm · 잔류 변형 "+num(stream.shell.rows[i][1])+" mm";
  id("sim-clock").textContent=num(Math.floor(t*stream.video_hz+1e-6)/stream.video_hz)+" s";
  id("scrub").value=i;
  id("scrub").setAttribute("aria-valuetext",num(t)+"초");
  id("vector-count").textContent="하중점 좌 "+display[0].length+" · 우 "+display[1].length;
  updateHistory(i,t,totals[i]);
  renderPair(current);
  if(!playing || !embedded)inspect();
  if(oldFrame!==frameIndex||force)queueCursor(i);
}
function pause(){
  cancelAnimationFrame(clockId);movie.pause();playing=false;
  id("play").textContent=id("modal-play").textContent="재생";
  id("play").setAttribute("aria-label",previewStart?"처음부터 재생":"재생");
}
function cancelReplayRequest(){replayGeneration++;}
function tick(){
  if(!playing || mode!=="replay")return;
  renderTime(movie.currentTime);
  clockId=requestAnimationFrame(tick);
}
function seekSample(i){
  pause();previewStart=false;
  const index=Math.max(0,Math.min(stream.rows.length-1,i));
  movie.currentTime=index/stream.tactile_hz;
  renderTime(index/stream.tactile_hz,true);
}
let moveHistory;
function setHistory(series,start,end) {
  moveHistory=drawForceHistory([id("history-lines"),id("right-history")],series,start,end,id("history-axis").value);
  id("history-legend").hidden=id("history-axis").value!=="all";
}
function updateHistory(index,t,pair) {
  if(!moveHistory)return;
  moveHistory(index);
  const choice=id("history-axis").value;
  pair.forEach((v,side)=>{
    id(side?"history-value-right":"history-value-left").textContent=choice==="all"?
      v.map(a=>num(a)).join(" / ")+" N":num(v[Number(choice)])+" N";
  });
  id("history-scale").textContent="현재 "+num(t)+" s · 100 Hz · 표본 간격 0.01 s";
}
function restoreHistory(){setHistory(totals,0,stream.duration_s);}
id("history-axis").addEventListener("change",()=>{
  if(mode==="live" && current)draw(current);
  else if(stream && current){restoreHistory();renderTime(current.t,true);}
});
for(const chart of [id("history-lines"),id("right-history")]){
  const plot=chart.ownerSVGElement;
  plot.addEventListener("click",event=>{
    if(mode!=="replay" || !stream)return;
    const p=new DOMPoint(event.clientX,event.clientY).matrixTransform(plot.getScreenCTM().inverse());
    seekSample(Math.round(Math.max(0,Math.min(1,(p.x-44)/444))*(stream.rows.length-1)));
  });
}
function showReplay(index){
  pause();restoreHistory();mode="replay";showLiveVendor=false;
  id("atlas-clip").hidden=false;id("sim-image").hidden=true;id("sim-image-note").hidden=true;
  id("commands").hidden=true;id("operator").hidden=true;id("playback").hidden=false;
  id("sim-source").textContent="50 fps";id("step-label").textContent="점검 동작";
  id("sim-note").textContent="카메라 50 Hz · 촉각 100 Hz · 같은 MuJoCo 시계";
  if(!stream.cameras.includes(camera))camera="close";
  selectMovieCamera();
  movie.currentTime=index/stream.tactile_hz;
  renderTime(index/stream.tactile_hz,true);updateButtons();
}
id("play").addEventListener("click",async()=>{
  if(playing){pause();queueCursor(sampleIndex);inspect();return;}
  if(!stream || mode!=="replay")return;
  if(previewStart || movie.currentTime>=stream.duration_s)movie.currentTime=0;
  previewStart=false;playing=true;
  id("play").textContent=id("modal-play").textContent="일시정지";
  id("play").setAttribute("aria-label","일시정지");
  const ticket=replayGeneration;
  try { await movie.play(); if(playing && ticket===replayGeneration){cancelAnimationFrame(clockId);tick();} }
  catch(error){if(playing){pause();message("영상을 재생할 수 없습니다 · "+error.message);}}
});
movie.addEventListener("ended",()=>{pause();renderTime(stream.duration_s,true);});
movie.addEventListener("error",()=>{pause();message("MuJoCo 영상 파일을 불러올 수 없습니다.");});
id("peak").addEventListener("click",()=>seekSample(peakSample));
id("scrub").addEventListener("input",()=>seekSample(Number(id("scrub").value)));
id("side").addEventListener("change",inspect);id("taxel").addEventListener("input",inspect);
function switchCamera(view) {
  camera=view;
  if(mode==="replay" && stream)selectMovieCamera();
  else if(current)draw(current);
}
document.querySelectorAll("[data-cam]").forEach(b=>b.addEventListener("click",()=>switchCamera(b.dataset.cam)));
id("camera-menu").addEventListener("change",e=>switchCamera(e.target.value));
document.querySelector('[data-source="replay"]').addEventListener("click",()=>{if(stream){message("");showReplay(Math.max(0,sampleIndex));}});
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
  else send("/api/start",{sample:id("sample").value,publish_board:referenceMode});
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
    const result=await request(referenceMode?"/api/status":"/api/status?simulation=1");statusOnline=true;liveReady=result.live===true;
    if(mode==="replay"&&current&&sampleIndex>=0)queueCursor(sampleIndex);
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
    if((!statusOnline || (referenceMode&&!vendorURL)) && !document.hidden)retryStatusTimer=setTimeout(checkStatus,5000);
  }
}
id("check-vendor").addEventListener("click",checkStatus);
document.addEventListener("visibilitychange",()=>{
  if(document.hidden)clearTimeout(retryStatusTimer);
  else if(isLocal&&!vendorURL)checkStatus();
});
if(isLocal){
  setHidden("check-vendor",!referenceMode);
  id("vendor-title").textContent="로컬 제조사 세션을 확인합니다";checkStatus();
}
async function loadReplay() {
  try{
    const base=trial==="deep"?"media/grasp/pxsr":"media/pxsr-replay";
    const sources=["media/monitor/"+trial+".json"];
    if(referenceMode)sources.push(trial==="deep"?"media/grasp/trace.json":"media/trace.json",base+"/index.json",base+"/right/index.json");
    const [raw,sim,left,right]=await Promise.all(sources.map(async url=>{
      const r=await fetch(url);if(!r.ok)throw new Error(url+" ("+r.status+")");return r.json();
    }));
    if(raw.taxel_xyz_mm?.length!==77 || raw.rows?.length!==1+raw.duration_s*raw.tactile_hz)
      throw new Error("측정점 또는 시각 인덱스 오류");
    if(referenceMode && ([left,right].some(v=>v.frames?.length!==sim.frames.length || v.frames.some((f,i)=>f.index!==i||f.t!==sim.frames[i].t)) ||
       left.slot!==0 || right.slot!==4))throw new Error("원본 캡처 인덱스 오류");
    trace=sim||{dt_s:.25,duration_s:raw.duration_s};points=raw.taxel_xyz_mm;nativeFrames=left?.frames||[];rightFrames=right?.frames||[];stream=raw;
    totals=stream.rows.map(forceTotals);
    rebuildField();
    peakSample=totals.reduce((best,v,i)=>v[0][2]+v[1][2]>totals[best][0][2]+totals[best][1][2]?i:best,0);
    makeDots();id("scrub").max=String(raw.rows.length-1);id("modal-seek").max=String(nativeFrames.length-1);
    await loadReplayMovie(movie,"media/monitor/"+trial+".mp4");
    if(mode==="replay"){
      const query=new URLSearchParams(location.search),given=query.get("frame");
      const src=given!==null && /^\d+$/.test(given)?Math.min(raw.duration_s,(Number(given)+1)*.25):null;
      previewStart=src===null;
      showReplay(src!==null?Math.round(src*raw.tactile_hz):(trial==="can"?550:trial==="vial"?300:peakSample));
      if(referenceMode && !embedded && query.get("zoom")==="1"){
        id("modal-side").value=query.get("side")==="1"?"1":"0";openModal();
      }
    }else if(current)draw(current);
  }catch(e){message("기록을 불러올 수 없습니다 · "+e.message);}
}
loadReplay();
if(isLocal && referenceMode)pollReference();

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

function updateModal(){
  const capture=archive(Number(id("modal-side").value));
  archivedPicture(id("native-large-image"),capture);
  id("modal-note").textContent=capture?"":"첫 원본 캡처 0.25 s";
  id("modal-time").textContent=capture?num(capture.t)+" s":"—";
  id("modal-seek").value=Math.max(0,frameIndex);
  id("modal-play").textContent=id("play").textContent;
}
function openModal(){
  pause();id("native-modal").showModal();updateModal();
}
id("enlarge-native").addEventListener("click",()=>{
  const side=tactileView==="right"?1:0;
  if(embedded){window.open("bench.html?reference=1&trial="+trial+"&frame="+frameIndex+"&zoom=1&side="+side,"_blank","noopener");return;}
  id("modal-side").value=String(side);openModal();
});
id("modal-side").addEventListener("change",updateModal);
id("close-native").addEventListener("click",()=>id("native-modal").close());
id("modal-seek").addEventListener("input",()=>seekSample(Math.round(nativeFrames[Number(id("modal-seek").value)].t*stream.tactile_hz)));
id("modal-play").addEventListener("click",()=>id("play").click());
