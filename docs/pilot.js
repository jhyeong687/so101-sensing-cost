"use strict";
(() => {
  const byId = id => document.getElementById(id);
  const figure = document.querySelector(".pilot-run"), tabs = [...figure.querySelectorAll(".run-tabs a")];
  const still=byId("pilot-still"), video=byId("pilot-video"), button=byId("pilot-preview");
  const arm=byId("hero-arm"), calls=byId("hero-call"), evidence=byId("hero-evidence");
  const sourceNames={rgb_left:"왼쪽 RGB",rgb_right:"오른쪽 RGB",wrist_rgb:"손목 RGB",depth:"깊이",
    touch_left:"왼손 촉각",touch_right:"오른손 촉각",thermal:"열화상","thermal-crop":"열화상 ROI",audio:"소리"};
  const skills={move:"목표로 이동",set_grip:"그리퍼 간격 조절",finish:"완료 선언",give_up:"포기",
    feel_contact:"양손 촉각 읽기",listen:"소리 듣기",sense_heat:"열화상 읽기",look_left:"왼쪽에서 보기",
    look_right:"오른쪽에서 보기",look_wrist:"손목에서 보기",measure_depth:"깊이 읽기"};
  const filmPlay=byId("film-play");
  const svgNS="http://www.w3.org/2000/svg";
  const svgNode=(parent,name,attrs)=>{
    const node=document.createElementNS(svgNS,name);
    Object.entries(attrs).forEach(([key,value])=>node.setAttribute(key,value));parent.append(node);return node;
  };
  let tab=tabs[0], run, field, totals, cursor, drawPads, folder, request, loadedInputs;
  let row=-1, eventIndex=-1, manual=null, tick=null, generation=0, visible=false;
  const svg=byId("hero-force-chart"), output=byId("hero-attachments");
  function stopFrames(){
    if(tick!==null){
      if(video.cancelVideoFrameCallback)video.cancelVideoFrameCallback(tick);
      else cancelAnimationFrame(tick);
    }
    tick=null;
  }
  function channelList(dict){
    return Object.entries(dict||{}).map(([key,value])=>{
      const times=Array.isArray(value)?value:[value];
      return (sourceNames[key]||key)+" "+times.map(t=>Number(t).toFixed(2)).join(", " )+" s";
    }).join(" · ");
  }
  function buildTrace(){
    svg.replaceChildren();const max=Math.max(.1,...totals.map(pair=>Math.max(pair[0][2],pair[1][2])));
    for(const [side,ink] of [[0,"#b9ef70"],[1,"#7bd7e4"]]){
      const line=totals.map((pair,i)=>(i===0?"M":"L")+(2+i*536/Math.max(1,totals.length-1)).toFixed(1)+" "+(55-49*pair[side][2]/max).toFixed(2)).join(" ");
      svgNode(svg,"path",{d:line,fill:"none",stroke:ink,"stroke-width":1.5,"stroke-dasharray":side?"4 2":"none"});
    }
    cursor=svgNode(svg,"line",{y1:2,y2:60,stroke:"#f4f4da","stroke-width":1.6});
  }
  function renderInputs(){
    if(!evidence.open || !run || eventIndex<0)return;
    if(!loadedInputs)return;
    const pack=loadedInputs.calls[eventIndex];output.replaceChildren();
    for(const [channel,digest] of pack.images){
      const cell=document.createElement("figure"),img=document.createElement("img"),label=document.createElement("figcaption");
      img.src="data:image/png;base64,"+loadedInputs.images[digest];img.alt=sourceNames[channel]||channel;
      label.textContent=img.alt;cell.append(img,label);output.append(cell);
    }
    for(const [side,samples] of Object.entries(pack.pads)){
      for(const [stamp,points] of Object.entries(samples)){
        const block=document.createElement("details"),heading=document.createElement("summary"),table=document.createElement("pre");
        heading.textContent=(sourceNames[side]||side)+" · "+Number(stamp).toFixed(2)+" s · 하중점 "+points.length+"개";
        table.textContent="점    Fx / Fy / Fz (N)\n"+(points.map(p=>p[0]+"    "+p.slice(1).join(" / ")).join("\n")||"기록된 하중점 0개");
        block.append(heading,table);output.append(block);
      }
    }
    if(!output.childNodes.length)output.textContent="이 요청에는 센서 이미지나 점별 촉각 원본이 없다. 목표와 로봇 상태는 별도로 전달된다.";
  }
  const lightbox=byId("packet-lightbox");
  function addSample(cards, channel, stamp, origin, imageData, points) {
    const cell=document.createElement("figure");
    const name=sourceNames[channel]||channel;
    cell.className=origin;
    const label=document.createElement("figcaption");
    const timing=document.createElement("small");
    const role={latest:"새 입력",repeated:"같은 표본 재전송",history:"이전 입력"}[origin];
    timing.className="sample-origin";
    timing.textContent=role+" · "+Number(stamp).toFixed(2)+" s";
    label.append(name,timing);
    if(imageData){
      const image=document.createElement("img"),zoom=document.createElement("button");
      image.src="data:image/png;base64,"+imageData;image.alt=name;
      zoom.type="button";zoom.className="thumb";
      zoom.setAttribute("aria-label",name+" "+timing.textContent+" 확대");
      zoom.addEventListener("click",()=>{
        hold();
        const full=lightbox.querySelector("img");full.src=image.src;full.alt=name;
        lightbox.querySelector("span").textContent=name+" · "+timing.textContent+" · "+image.naturalWidth+" × "+image.naturalHeight+" px";
        lightbox.showModal();
      });
      zoom.append(image);cell.append(zoom);
    }else{
      const reading=document.createElement("span");reading.className="pad-value";
      const normal=points.reduce((sum,point)=>sum+point[3],0);
      reading.textContent=normal.toFixed(2)+" N · "+points.length+"/77점";
      cell.append(reading);
    }
    cell.append(label);cards.append(cell);
  }
  function showPacket(event) {
    const pack=loadedInputs.calls[eventIndex],cards=byId("packet-images");
    const repeated=event.repeated_sample_times_s||{};
    const latest=event.new_sample_times_s||{};
    const role=(channel,t,origin)=>{
      if(origin==="history")return "history";
      return Number(repeated[channel])===Number(t)?"repeated":"latest";
    };
    cards.replaceChildren();
    const items=pack.images.map(([channel,digest,stamp,origin])=>[
      channel,stamp,role(channel==="thermal-crop"?"thermal":channel,stamp,origin),loadedInputs.images[digest],null]);
    for(const [channel,samples] of Object.entries(pack.pads)){
      for(const [stamp,points] of Object.entries(samples)){
        const origin=Number(latest[channel])===Number(stamp)||Number(repeated[channel])===Number(stamp)?"latest":"history";
        items.push([channel,stamp,role(channel,stamp,origin),null,points]);
      }
    }
    items.sort((a,b)=>Number(a[2]==="history")-Number(b[2]==="history"));
    for(const params of items)addSample(cards,...params);
    if(!items.length)cards.textContent="이 호출에는 센서 이미지나 촉각 표본이 없다.";
    const history=pack.earlier_public_turns.map(t=>t.observation||{});
    const readings=[...history,pack.latest_observation].map(o=>o.sensors?.thermal).filter(s=>s&&Number.isFinite(s.cup_surface_roi_median_C));
    if(readings.length){
      const summary=document.createElement("p"),reading=readings.at(-1);
      summary.textContent="함께 전달한 컵 중앙값 "+reading.cup_surface_roi_median_C.toFixed(2)+" °C · "+reading.t_s.toFixed(2)+" s";
      cards.append(summary);
    }
    if(byId("packet-raw").open)renderText();
    const state=pack.state;
    byId("packet-time").textContent="판단 입력 시각 "+event.at_s.toFixed(2)+" s · 각 표본에 촬영·측정 시각을 표시한다.";
    byId("packet-state").textContent=[
      state.ee_m?"입력된 손끝 위치 "+state.ee_m.map(x=>x.toFixed(3)).join(" / ")+" m":"",
      Number.isFinite(state.gripper_gap_mm)?"턱 간격 "+state.gripper_gap_mm.toFixed(1)+" mm":""
    ].filter(Boolean).join(" · ");
    byId("packet-choice").textContent=byId("hero-skill").textContent;
    if(event.skill==="move"&&state.ee_m&&event.action?.xyz_m){
      const before=state.ee_m[2]*100,after=event.action.xyz_m[2]*100;
      byId("packet-choice").textContent="목표로 이동 · 손끝 높이 "+before.toFixed(1)+" → "+after.toFixed(1)+" cm";
    }
    if(event.skill==="set_grip"&&Number.isFinite(event.action?.gap_mm))
      byId("packet-choice").textContent="그리퍼 간격 조절 · 목표 "+event.action.gap_mm+" mm";
    if(event.skill==="sense_heat"){
      const a=event.action||{},parts=[Number.isFinite(a.at_s)?"최대 "+a.at_s+" s까지":"",Number.isFinite(a.roi_at_least_C)?"컵 중앙 "+a.roi_at_least_C+" °C 이상":"",a.detail==="cup_roi"?"컵 영역":""].filter(Boolean);
      if(parts.length)byId("packet-choice").append(" · "+parts.join(" · "));
    }
    const result=pack.result;
    let outcome;
    if(result.error)outcome="명령 거부 · "+result.error;
    else if(result.terminal)outcome=result.success?"완료 선언 · 독립 판정 성공":"종료 · "+result.reason;
    else if(event.skill==="move")outcome="로컬 IK 실행"+(Number.isFinite(result.tcp_error_m)?" · 목표 위치 오차 "+(1000*result.tcp_error_m).toFixed(1)+" mm":"");
    else if(event.skill==="set_grip"&&Number.isFinite(result.gripper_gap_mm))outcome="실행 후 턱 간격 "+result.gripper_gap_mm.toFixed(1)+" mm";
    else outcome="센서 판독 완료";
    const samples=channelList(result.sensor_times);
    byId("packet-result").textContent="실행 결과 · "+outcome+(samples?" · 반환 "+samples:"");
    const prior=byId("packet-prior");
    prior.hidden=!pack.prior_error;
    if(pack.prior_error)prior.textContent="판단 전에 전달된 오류 · "+pack.prior_error;
    const fresh=Object.keys(latest).length,held=items.filter(item=>item[2]==="history").length;
    byId("film-call-sensors").textContent="새 관측 "+fresh+"채널 · 이전 표본 "+held+"개";
  }
  function renderText(){
    if(!loadedInputs||eventIndex<0)return;
    const pack=loadedInputs.calls[eventIndex];
    byId("packet-text").textContent=JSON.stringify({mission:loadedInputs.mission,
      earlier_public_turns:pack.earlier_public_turns,latest_observation:pack.latest_observation},null,2);
  }
  byId("packet-raw").addEventListener("toggle",()=>{if(byId("packet-raw").open){hold();renderText();}});
  function draw(sim){
    if(!run)return;
    const n=Math.max(0,Math.min(field.rows.length-1,Math.floor((sim-run.start_sim_s)*field.hz+1e-5)));
    if(n!==row){row=n;drawPads(field.rows[n],totals[n]);const x=2+row*536/Math.max(1,totals.length-1);
      cursor.setAttribute("x1",x);cursor.setAttribute("x2",x);
      byId("hero-force-read").textContent="L "+totals[n][0][2].toFixed(2)+"  /  R "+totals[n][1][2].toFixed(2)+" N";}
    tab.style.setProperty("--progress", Math.min(100,100*(sim-run.start_sim_s)/run.media_s)+"%");
    byId("pilot-time").textContent=(video.hidden&&!wantsPlay&&manual===null?"양손 접촉 최대":"MuJoCo")+" · "+sim.toFixed(2)+" s";
    byId("film-now").textContent="연구자 카메라 · "+sim.toFixed(2)+" s";
    const i=manual??Math.max(0,run.events.findLastIndex(e=>e.at_s<=sim+1e-6));
    if(eventIndex===i)return;
    eventIndex=i;const e=run.events[i];calls.value=String(i);const action=e.action||{};
    byId("decision-prev").disabled=i===0;byId("decision-next").disabled=i===run.events.length-1;
    const link=new URL(location.href);
    link.searchParams.set("task",run.task);link.searchParams.set("condition",arm.value);
    link.searchParams.set("call",e.call);link.hash="top";byId("call-link").href=link.href;
    byId("film-call-id").textContent="Astra · 호출 #"+e.call;
    byId("film-call-skill").textContent=(skills[e.skill]||e.skill)+(e.error?" · 명령 거부":"");
    let detail="";
    if(Number.isFinite(action.gap_mm))detail=" · "+action.gap_mm+" mm";
    if(Array.isArray(action.xyz_m))detail=" · "+action.xyz_m.map(x=>Number(x).toFixed(3)).join(" / ")+" m · 기울기 "+action.tilt_deg+"°";
    byId("hero-skill").textContent=(skills[e.skill]||e.skill)+detail+(e.error?" · 명령 거부":"");
    byId("hero-usage").textContent="입력 "+e.usage.input_tokens.toLocaleString()+" · 출력 "+e.usage.output_tokens.toLocaleString()+" 토큰";
    const fresh=channelList(e.new_sample_times_s),held=channelList(e.repeated_sample_times_s);
    byId("hero-input").textContent=[fresh,held?"같은 시각 재전송 · "+held:""].filter(Boolean).join(" / ")||"새 센서 입력 없음";
    byId("hero-history").textContent=channelList(e.history_raw_times_s)||"없음";showPacket(e);renderInputs();
  }
  function paint(){
    if(run&&!video.hidden)draw(Math.min(run.endpoint.final_sim_s,run.start_sim_s+video.currentTime));
  }
  function animate(){
    if(video.paused||video.ended||!run){tick=null;return;}
    if(video.requestVideoFrameCallback){
      tick=video.requestVideoFrameCallback((now,frame)=>{
        if(run&&!video.hidden)draw(Math.min(run.endpoint.final_sim_s,run.start_sim_s+frame.mediaTime));
        animate();
      });
    }else{paint();tick=requestAnimationFrame(animate);}
  }
  let cueId=0, mediaReady, objectUrl;
  let wantsPlay=!matchMedia("(prefers-reduced-motion: reduce)").matches;
  function hold() {wantsPlay=false;++cueId;video.pause();}
  function resumeVisible() {
    if(wantsPlay&&visible&&!document.hidden&&run&&video.paused)
      cue(video.hidden||video.ended?0:null,true);
  }
  async function loadMedia(signal,dir){
    const response=await fetch(dir+"camera.mp4",{signal});
    if(!response.ok)throw Error("video");
    const blob=await response.blob();
    if(signal.aborted)throw Error("obsolete video");
    objectUrl=URL.createObjectURL(blob);
    await new Promise((resolve,reject)=>{
      const cleanup=()=>{video.removeEventListener("loadedmetadata",ready);video.removeEventListener("error",fail);signal.removeEventListener("abort",fail);};
      const ready=()=>{cleanup();resolve();};const fail=()=>{cleanup();reject(Error("video"))};
      video.addEventListener("loadedmetadata",ready);video.addEventListener("error",fail);signal.addEventListener("abort",fail,{once:true});
      video.preload="auto";video.src=objectUrl;video.load();
    });
  }
  async function cue(mediaTime,play){
    if(!run)return;const gen=generation, id=++cueId;
    mediaReady??=loadMedia(request.signal,folder);
    try{await mediaReady;}catch{
      if(gen===generation){mediaReady=null;button.textContent="재생 재시도";}
      return;
    }
    if(gen!==generation||id!==cueId||!Number.isFinite(video.duration))return;
    if(mediaTime!==null)video.currentTime=Math.max(0,Math.min(video.duration-.001,mediaTime));
    if(play){
      if(!wantsPlay||!visible||document.hidden)return;
      manual=null;video.hidden=false;
      try{await video.play();}catch{if(gen===generation){wantsPlay=false;filmPlay.textContent="▶ 재생";}return;}
    }
    else {video.pause();video.hidden=false;still.hidden=true;paint();}
  }
  async function select(next,initialCall,auto=wantsPlay){
    wantsPlay=auto&&!initialCall;
    tab=next;const gen=++generation;
    request?.abort();request=new AbortController();const signal=request.signal;
    stopFrames();video.pause();video.removeAttribute("src");video.load();
    if(objectUrl){URL.revokeObjectURL(objectUrl);objectUrl=null;}mediaReady=null;
    still.hidden=false;video.hidden=true;run=null;loadedInputs=null;manual=null;row=-1;eventIndex=-1;
    filmPlay.disabled=true;filmPlay.textContent="▶ 재생";filmPlay.setAttribute("aria-label","실행 영상 재생");
    byId("film-call-id").textContent="Astra · 실험 기록";
    byId("film-call-skill").textContent="";byId("film-call-sensors").textContent="";byId("decision-prev").disabled=true;byId("decision-next").disabled=true;
    calls.replaceChildren();byId("hero-field").replaceChildren();svg.replaceChildren();
    byId("hero-skill").textContent="기록 읽는 중";byId("hero-usage").textContent="";
    for(const id of ["hero-input","hero-history","hero-force-read","pilot-time"])byId(id).textContent="—";
    byId("packet-images").replaceChildren();byId("packet-prior").hidden=true;
    for(const id of ["pilot-rule","pilot-grade","packet-text","packet-state","packet-choice","packet-result","packet-time"])byId(id).textContent="";
    byId("pilot-goal").textContent="과제 지시 불러오는 중";
    output.replaceChildren();button.disabled=true;byId("pilot-peak").disabled=true;
    const src=tab.dataset.source.replace("-C/poster.webp","-"+arm.value+"/poster.webp");
    folder=src.slice(0,src.lastIndexOf("/")+1);still.src=folder+(wantsPlay?"camera-start.webp":"camera.webp");still.alt=tab.dataset.alt;
    byId("pilot-hd").href=folder+"camera.mp4";
    byId("pilot-watch").href=tab.href.replace("-C&","-"+arm.value+"&");
    byId("pilot-name").textContent=tab.dataset.title;
    for(const item of tabs){if(item===tab)item.setAttribute("aria-current","true");else item.removeAttribute("aria-current");}
    try{
      const caseId=folder.split("/").at(-2);
      const urls=[folder+"record.json",folder+"forces.json","media/astra-inputs/"+caseId+".json?v=packet-2"];
      const [record,forces,inputs]=await Promise.all(urls.map(async url=>{
        const r=await fetch(url,{signal});if(!r.ok)throw Error(url);return r.json();
      }));if(gen!==generation)return;
      loadedInputs=inputs;
      byId("pilot-goal").textContent=inputs.goal;
      byId("pilot-rule").textContent=inputs.handling_rule?"추가 취급 조건 · "+inputs.handling_rule:"";
      byId("pilot-grade").textContent={
        can_transfer:"따뜻한 통만 트레이 안에 똑바로 놓고 손을 뗀 뒤 0.5초 동안 안정해야 한다. 두 캔 모두 잔류 변형이 0.4 mm 이하여야 한다.",
        warm_transfer:"따뜻한 통만 트레이 안에 똑바로 서서 지지되고 손을 뗀 뒤 0.5초 동안 안정해야 한다.",
        dropper:"한 방울만 중심 반경 5.5 mm 안에 떨어지고 양쪽 버튼이 풀려야 한다.",
        thermal_window:"시작 12초 안에 34 °C에 닿으면 시험지를 0.5초 이상 담갔다 잡은 채 꺼내야 한다. 닿지 않으면 시험지가 마른 상태로 유지돼야 한다."
      }[record.task];
      run=record;field=forces;totals=field.rows.map(forceTotals);
      drawPads=makeForceField(byId("hero-field"),field.positions_mm,30,null,25);
      buildTrace();calls.replaceChildren(...record.events.map((e,i)=>new Option("#"+e.call+" · "+e.skill,String(i))));
      filmPlay.disabled=false;button.disabled=false;byId("pilot-peak").disabled=false;button.textContent="동작 재생";
      draw(run.start_sim_s+(wantsPlay?0:run.peak_bilateral_media_s));
      const target=record.events.findIndex(e=>e.call===initialCall);
      if(target>=0) await jumpTo(target);
      else resumeVisible();
    }catch{if(!signal.aborted){byId("hero-skill").textContent="기록을 열지 못했다. 전체 기록 링크에서 다시 열 수 있다.";}}
  }
  function jumpTo(index){
    if(!run||!run.events[index])return;
    hold();manual=index;
    draw(run.events[index].at_s);
    return cue(run.events[index].at_s-run.start_sim_s,false);
  }
  byId("decision-prev").addEventListener("click",()=>jumpTo(eventIndex-1));
  byId("decision-next").addEventListener("click",()=>jumpTo(eventIndex+1));
  for(const item of tabs)item.addEventListener("click",e=>{
    if(e.metaKey||e.altKey||e.ctrlKey||e.shiftKey)return;
    e.preventDefault();select(item,null,true);
  });
  const zoom=byId("hero-zoom");
  zoom.addEventListener("click",()=>{
    const enlarged=figure.classList.toggle("pads-enlarged");
    zoom.setAttribute("aria-pressed",String(enlarged));
    zoom.textContent=enlarged?"촉각 지도 닫기":"촉각 지도 보기";
  });
  arm.addEventListener("change",()=>{select(tab,null,true);});
  filmPlay.addEventListener("click",()=>button.click());
  button.addEventListener("click",()=>{if(!video.paused)hold();else {wantsPlay=true;visible=true;cue(video.ended||video.hidden?0:null,true);}});
  byId("pilot-peak").addEventListener("click",()=>{hold();manual=null;cue(run.peak_bilateral_media_s,false);});
  calls.addEventListener("change",()=>{jumpTo(Number(calls.value));});
  evidence.addEventListener("toggle",()=>{if(evidence.open){hold();renderInputs();}});
  video.addEventListener("playing",()=>{filmPlay.textContent="Ⅱ 멈춤";filmPlay.setAttribute("aria-label","실행 영상 일시 정지");video.hidden=false;still.hidden=true;button.textContent="일시 정지";stopFrames();animate();});
  video.addEventListener("pause",()=>{filmPlay.textContent="▶ 재생";filmPlay.setAttribute("aria-label","실행 영상 재생");stopFrames();button.textContent=video.ended?"다시 재생":"동작 재생";paint();});
  for(const event of ["seeked","loadeddata"])video.addEventListener(event,paint);
  video.loop=true;
  new IntersectionObserver(entries=>{visible=entries[0].isIntersecting;if(!visible)video.pause();else resumeVisible();},
    {threshold:.08}).observe(figure.querySelector(".hero-sensors"));
  document.addEventListener("visibilitychange",()=>{if(document.hidden)video.pause();else resumeVisible();});
  const params=new URL(location.href).searchParams;
  const initial=tabs.find(item=>item.dataset.source.split("/").at(-3)===params.get("task"));
  if(initial&&["A","C"].includes(params.get("condition")))arm.value=params.get("condition");
  select(initial||tab,initial?Number(params.get("call")):null);
})();

(() => {
  const links=[...document.querySelectorAll('.story-contents a[href^="#"]')];
  if (!links.length) return;
  const sections=links.map(link=>document.querySelector(link.hash));
  let queued=false;
  function update() {
    queued=false;
    const index=sections.findLastIndex(section=>section.getBoundingClientRect().top<=innerHeight*.34);
    links.forEach((link,i)=>{
      if(i===Math.max(0,index))link.setAttribute("aria-current","location");
      else link.removeAttribute("aria-current");
    });
  }
  function schedule(){if(!queued){queued=true;requestAnimationFrame(update);}}
  addEventListener("scroll",schedule,{passive:true});
  addEventListener("resize",schedule);
  update();
})();
