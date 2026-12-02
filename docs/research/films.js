"use strict";
(async () => {
  const id=name=>document.getElementById(name);
  const video=id("agent-film"), cases=id("film-case"), calls=id("film-call"), mode=id("film-clock");
  const root="../media/astra/";
  const grades={success:"성공",failed:"조작 실패",timeout:"호출 상한 종료",infrastructure_error:"서비스 중단"};
  const labels={rgb_left:"왼쪽 RGB",rgb_right:"오른쪽 RGB",wrist_rgb:"손목 RGB",depth:"깊이",
    audio:"소리",touch_left:"왼쪽 촉각",touch_right:"오른쪽 촉각",thermal:"열화상"};
  let records=[],current,forces,drawPads,loading,mediaLoad,objectUrl,selectedCall,lastRow,lastCall,animation;
  function duration(t){
    const s=Math.max(0,t);
    return Math.floor(s/60)+"분 "+(s%60).toFixed(2)+"초";
  }
  function seek(seconds){
    if(video.readyState>=1)video.currentTime=Math.max(0,Math.min(seconds,Math.max(0,video.duration-.001)));
  }
  function describe(event){
    if(!event||event.call===lastCall)return;
    lastCall=event.call;calls.value=String(event.call);
    const list=fields=>Object.keys(fields||{}).map(k=>labels[k]||k).join(", ")||"없음";
    const usage=event.usage?"입력 "+event.usage.input_tokens.toLocaleString("ko-KR")+" · 출력 "+
      event.usage.output_tokens.toLocaleString("ko-KR")+"토큰":"사용 기록 미수신";
    id("film-observation").textContent="#"+event.call+"  "+event.skill+"  ·  "+usage+
      "  │  새 관측  "+list(event.new_sample_times_s)+"  │  같은 시각 재전송  "+list(event.repeated_sample_times_s)+
      "  │  이력에서 다시 실은 원본  "+list(event.history_raw_times_s);
  }
  function segment(){
    const events=current.real_clock.events;
    return events.find(e=>video.currentTime<e.end_s)||events.at(-1);
  }
  function simToWall(sim){
    const es=current.real_clock.events;
    const e=es.find(r=>r.sim_after_s>r.sim_before_s && sim>=r.sim_before_s && sim<=r.sim_after_s);
    if(!e)return sim<=current.start_sim_s?0:es.at(-1).end_s;
    return e.returned_s+(e.end_s-e.returned_s)*(sim-e.sim_before_s)/(e.sim_after_s-e.sim_before_s);
  }
  function position(){
    if(mode.value==="episode"){
      const sim=Math.min(current.endpoint.final_sim_s,current.start_sim_s+video.currentTime);
      let event=current.events.findLast(e=>e.at_s<=sim+1e-6)||current.events[0];
      if(selectedCall && Math.abs(selectedCall.at_s-sim)<1/current.fps+.001)event=selectedCall;
      return {sim,event,label:"MuJoCo "+sim.toFixed(2)+" s",waiting:false};
    }
    const e=segment(), waiting=video.currentTime<e.returned_s;
    const fraction=waiting?0:Math.min(1,(video.currentTime-e.returned_s)/Math.max(.000001,e.end_s-e.returned_s));
    const sim=e.sim_before_s+fraction*(e.sim_after_s-e.sim_before_s);
    const label="전체 경과 "+duration(video.currentTime)+" / "+duration(current.real_clock.duration_s)+
      " · MuJoCo "+sim.toFixed(2)+" s · #"+e.call+" "+(waiting?"응답 대기 "+duration(video.currentTime-e.start_s)+" / "+duration(e.returned_s-e.start_s):"로컬 실행");
    return {sim,event:current.events[e.call-1],label,waiting};
  }
  function paint(){
    if(!current||!forces||!drawPads||video.readyState<1)return;
    const p=position();describe(p.event);id("film-position").textContent=p.label;
    id("film-skip").disabled=!p.waiting;
    const row=Math.min(forces.rows.length-1,Math.max(0,Math.floor((p.sim-current.start_sim_s)*forces.hz+1e-6)));
    if(row!==lastRow){
      lastRow=row;
      const pads=forces.rows[row];
      drawPads(pads,forceTotals(pads));
      id("film-force-time").textContent=(current.start_sim_s+row/forces.hz).toFixed(2)+" s · 접촉점 "+pads[0].length+" / "+pads[1].length;
    }
  }
  function animationTick(){
    paint();if(!video.paused&&!video.ended)animation=requestAnimationFrame(animationTick);
  }
  function buildPads(){
    const svg=id("film-field");svg.replaceChildren();lastRow=-1;
    drawPads=forces?makeForceField(svg,forces.positions_mm,Number(id("film-gain").value),null,25):null;
    paint();
  }
  async function json(name,options){
    const r=await fetch(name,options);if(!r.ok)throw Error("record");return r.json();
  }
  async function loadMovie(startAt=0){
    const permalink = new URL(location.href);
    permalink.searchParams.set("film", cases.value);
    permalink.searchParams.set("clock", mode.value);
    permalink.hash = "films";
    id("film-link").href = permalink.href;
    mediaLoad?.abort(); mediaLoad=new AbortController();
    const signal=mediaLoad.signal;
    const url=root+cases.value+"/"+mode.value+".mp4";
    video.pause();
    const previous=objectUrl;
    try {
      const r=await fetch(url,{signal});if(!r.ok)throw Error("movie");const blob=await r.blob();
      if(signal.aborted)return;
      objectUrl=URL.createObjectURL(blob);video.dataset.file=url;
      video.addEventListener("loadedmetadata",()=>{if(!signal.aborted){seek(startAt);paint();}},{once:true});
      video.poster=root+cases.value+"/poster.webp";video.src=objectUrl;
      if(previous)URL.revokeObjectURL(previous);
      id("film-player").hidden=false;
    } catch (error){if(!signal.aborted)id("film-status").textContent="영상 파일을 열 수 없습니다.";}
  }
  async function load(){
    loading?.abort();mediaLoad?.abort();loading=new AbortController();
    const options={signal:loading.signal};
    video.pause();id("film-player").hidden=true;current=null;forces=null;selectedCall=null;lastCall=null;lastRow=-1;
    if(!cases.value){
      video.removeAttribute("src");video.removeAttribute("poster");video.load();
      if(objectUrl){URL.revokeObjectURL(objectUrl);objectUrl=null;}
      id("film-status").textContent="이 과제에서 종료 판정까지 확인한 영상이 올라오면 이곳에 표시됩니다.";return;
    }
    id("film-status").textContent="원장과 측정 시각을 읽고 있습니다.";
    const dir=root+cases.value+"/";
    try{
      const [data,raw]=await Promise.all([json(dir+"record.json",options),json(dir+"forces.json",options)]);
      if(options.signal.aborted)return;
      current=data;forces=raw;buildPads();
      const e=data.endpoint;
      id("film-status").textContent=(grades[e.recorded_outcome]||e.recorded_outcome)+" · "+data.events.length+
        "회 호출 · "+(data.real_clock.basis==="utc"?"UTC 기록 경과 ":"기록된 대기·로컬 시간 합 ")+duration(data.real_clock.duration_s)+
        " · MuJoCo "+(e.final_sim_s-data.start_sim_s).toFixed(2)+"초"+(data.frames===1?" · 물리 동작 전 종료":"");
      for(const [key,file] of [["film-elapsed","elapsed.mp4"],["film-mp4","episode.mp4"],["film-json","record.json"],["film-npz","sensors.npz"]])id(key).href=dir+file;
      id("film-contact").disabled=!(data.peak_bilateral_N>0);
      calls.replaceChildren(new Option("호출 선택",""),...data.events.map(r=>new Option("#"+r.call+"  "+r.skill+" · 대기 "+duration(r.wall_s)+(r.error?" · 오류":""),r.call)));
      await loadMovie();
    }catch{if(!options.signal.aborted)id("film-status").textContent="영상 기록을 열 수 없습니다.";}
  }
  function selectCases(preferred){
    const filtered=records.filter(r=>r.cohort===id("film-cohort").value && r.task===id("film-task").value);
    cases.replaceChildren(...filtered.map(r=>new Option(r.case+" · "+(grades[r.outcome]||r.outcome),r.path)));
    if(filtered.some(r=>r.path===preferred))cases.value=preferred;
    cases.disabled=!filtered.length;load();
  }
  mode.addEventListener("change",()=>{if(current){selectedCall=null;lastCall=null;loadMovie();}});
  id("film-gain").addEventListener("change",buildPads);
  calls.addEventListener("change",()=>{
    const e=current?.events.find(r=>r.call===Number(calls.value));
    if(e){video.pause();selectedCall=e;seek(mode.value==="elapsed"?current.real_clock.events[e.call-1].start_s:e.at_s-current.start_sim_s);describe(e);}
  });
  id("film-contact").addEventListener("click",()=>{
    if(current){selectedCall=null;video.pause();const t=current.peak_bilateral_media_s;seek(mode.value==="elapsed"?simToWall(t+current.start_sim_s):t);}
  });
  id("film-skip").addEventListener("click",()=>{if(current&&mode.value==="elapsed")seek(segment().returned_s);});
  video.addEventListener("play",()=>{selectedCall=null;cancelAnimationFrame(animation);animationTick();});
  for(const type of ["timeupdate","seeked","loadeddata","pause"])video.addEventListener(type,paint);
  for(const name of ["film-cohort","film-task"])id(name).addEventListener("change",selectCases);
  cases.addEventListener("change",load);
  try{
    records=await json(root+"index.json");
    const query = new URL(location.href).searchParams;
    if (query.get("clock") === "episode") mode.value = "episode";
    const requested=query.get("film");
    const record=records.find(r=>r.path===requested);
    if(record){
      id("film-cohort").value=record.cohort;
      id("film-task").value=record.task;
    }
    selectCases(record?.path);
  }catch{id("film-status").textContent="영상 목록을 열 수 없습니다.";}
})();
