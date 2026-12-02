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
  let tab=tabs[0], run, field, totals, cursor, drawPads, folder, request, loadedInputs, inputRequest;
  let row=-1, eventIndex=-1, manual=null, tick=null, generation=0, interacted=false, introPlayed=false, visible=false;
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
    if(!loadedInputs){ fetchInputs();return; }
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
    if(!output.childNodes.length)output.textContent="이 요청에는 센서 이미지나 점별 촉각 원본이 없습니다. 목표와 로봇 상태는 별도로 전달됩니다.";
  }
  async function fetchInputs(){
    if(inputRequest)return;
    inputRequest=new AbortController();const signal=inputRequest.signal;output.textContent="해당 실행의 전송 기록을 읽고 있습니다.";
    try{
      const r=await fetch("media/astra-inputs/"+run.case+".json",{signal});if(!r.ok)throw Error();
      const data=await r.json();if(signal.aborted)return;loadedInputs=data;renderInputs();
    }catch{if(!signal.aborted){inputRequest=null;output.textContent="원본을 열 수 없습니다. 전체 기록에서 확인해 주세요.";}}
  }
  function draw(sim){
    if(!run)return;
    const n=Math.max(0,Math.min(field.rows.length-1,Math.floor((sim-run.start_sim_s)*field.hz+1e-5)));
    if(n!==row){row=n;drawPads(field.rows[n],totals[n]);const x=2+row*536/Math.max(1,totals.length-1);
      cursor.setAttribute("x1",x);cursor.setAttribute("x2",x);
      byId("hero-force-read").textContent="L "+totals[n][0][2].toFixed(2)+"  /  R "+totals[n][1][2].toFixed(2)+" N";}
    tab.style.setProperty("--progress", Math.min(100,100*(sim-run.start_sim_s)/run.media_s)+"%");
    byId("pilot-time").textContent=(video.hidden?"양손 접촉 최대":"MuJoCo")+" · "+sim.toFixed(2)+" s";
    const i=manual??Math.max(0,run.events.findLastIndex(e=>e.at_s<=sim+1e-6));
    if(eventIndex===i)return;
    eventIndex=i;const e=run.events[i];calls.value=String(i);const action=e.action||{};
    byId("film-call-id").textContent="Astra · 호출 #"+e.call;
    byId("film-call-skill").textContent=(skills[e.skill]||e.skill)+(e.error?" · 명령 거부":"");
    const freshNames=Object.keys(e.new_sample_times_s||{}).map(key=>sourceNames[key]||key);
    byId("film-call-sensors").textContent=freshNames.length?"새 입력 · "+(freshNames.length>2?freshNames.length+"개 채널":freshNames.join(" · ")):"새 센서 입력 없음";
    let detail="";
    if(Number.isFinite(action.gap_mm))detail=" · "+action.gap_mm+" mm";
    if(Array.isArray(action.xyz_m))detail=" · "+action.xyz_m.map(x=>Number(x).toFixed(3)).join(" / ")+" m";
    byId("hero-skill").textContent=(skills[e.skill]||e.skill)+detail+(e.error?" · 명령 거부":"");
    byId("hero-usage").textContent="입력 "+e.usage.input_tokens.toLocaleString()+" · 출력 "+e.usage.output_tokens.toLocaleString()+" 토큰";
    const fresh=channelList(e.new_sample_times_s),held=channelList(e.repeated_sample_times_s);
    byId("hero-input").textContent=[fresh,held?"같은 시각 재전송 · "+held:""].filter(Boolean).join(" / ")||"새 센서 입력 없음";
    byId("hero-history").textContent=channelList(e.history_raw_times_s)||"없음";renderInputs();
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
  async function loadMedia(signal,dir){
    const response=await fetch(dir+"episode.mp4",{signal});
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
    if(play){manual=null;try{await video.play();}catch{return;}}
    else {video.pause();video.hidden=false;still.hidden=true;paint();}
  }
  const reduce=matchMedia("(prefers-reduced-motion: reduce)");
  function intro(){
    if(!run||introPlayed||interacted||!visible||document.hidden||reduce.matches)return;
    introPlayed=true;cue(run.peak_bilateral_media_s,true);
  }
  async function select(next){
    tab=next;const gen=++generation;
    request?.abort();inputRequest?.abort();inputRequest=null;request=new AbortController();const signal=request.signal;
    stopFrames();video.pause();video.removeAttribute("src");video.load();
    if(objectUrl){URL.revokeObjectURL(objectUrl);objectUrl=null;}mediaReady=null;
    still.hidden=false;video.hidden=true;run=null;loadedInputs=null;manual=null;row=-1;eventIndex=-1;
    filmPlay.disabled=true;filmPlay.textContent="▶ 재생";filmPlay.setAttribute("aria-label","실행 영상 재생");
    byId("film-call-id").textContent="Astra · 실험 기록";
    byId("film-call-skill").textContent="";byId("film-call-sensors").textContent="";
    calls.replaceChildren();byId("hero-field").replaceChildren();svg.replaceChildren();
    byId("hero-skill").textContent="기록 읽는 중";byId("hero-usage").textContent="";
    for(const id of ["hero-input","hero-history","hero-force-read","pilot-time"])byId(id).textContent="—";
    output.replaceChildren();button.disabled=true;byId("pilot-peak").disabled=true;
    const src=tab.dataset.source.replace("-C/poster.webp","-"+arm.value+"/poster.webp");
    folder=src.slice(0,src.lastIndexOf("/")+1);still.src=src;still.alt=tab.dataset.alt;
    byId("pilot-watch").href=tab.href.replace("-C&","-"+arm.value+"&");
    byId("pilot-name").textContent=tab.dataset.title;
    for(const item of tabs){if(item===tab)item.setAttribute("aria-current","true");else item.removeAttribute("aria-current");}
    try{
      const [record,forces]=await Promise.all(["record.json","forces.json"].map(async name=>{
        const r=await fetch(folder+name,{signal});if(!r.ok)throw Error(name);return r.json();
      }));if(gen!==generation)return;
      run=record;field=forces;totals=field.rows.map(forceTotals);
      drawPads=makeForceField(byId("hero-field"),field.positions_mm,30,null,25);
      buildTrace();calls.replaceChildren(...record.events.map((e,i)=>new Option("#"+e.call+" · "+e.skill,String(i))));
      filmPlay.disabled=false;button.disabled=false;byId("pilot-peak").disabled=false;button.textContent="동작 재생";
      draw(run.start_sim_s+run.peak_bilateral_media_s);intro();
    }catch{if(!signal.aborted){byId("hero-skill").textContent="기록을 열지 못했습니다. 전체 기록 링크를 이용해 주세요.";}}
  }
  for(const item of tabs)item.addEventListener("click",e=>{
    if(e.metaKey||e.altKey||e.ctrlKey||e.shiftKey)return;
    e.preventDefault();interacted=true;select(item);
  });
  const zoom=byId("hero-zoom");
  zoom.addEventListener("click",()=>{
    const enlarged=figure.classList.toggle("pads-enlarged");
    zoom.setAttribute("aria-pressed",String(enlarged));
    zoom.textContent=enlarged?"기본 배치":"촉각 확대";
  });
  arm.addEventListener("change",()=>{interacted=true;select(tab);});
  filmPlay.addEventListener("click",()=>button.click());
  button.addEventListener("click",()=>{interacted=true;if(!video.paused)video.pause();else cue(video.ended||video.hidden?0:null,true);});
  byId("pilot-peak").addEventListener("click",()=>{interacted=true;manual=null;cue(run.peak_bilateral_media_s,false);});
  calls.addEventListener("change",()=>{interacted=true;manual=Number(calls.value);cue(run.events[manual].at_s-run.start_sim_s,false);});
  evidence.addEventListener("toggle",()=>{if(evidence.open){interacted=true;video.pause();renderInputs();}});
  video.addEventListener("playing",()=>{filmPlay.textContent="Ⅱ 멈춤";filmPlay.setAttribute("aria-label","실행 영상 일시 정지");video.hidden=false;still.hidden=true;button.textContent="일시 정지";stopFrames();animate();});
  video.addEventListener("pause",()=>{filmPlay.textContent="▶ 재생";filmPlay.setAttribute("aria-label","실행 영상 재생");stopFrames();button.textContent=video.ended?"다시 재생":"동작 재생";paint();});
  for(const event of ["seeked","loadeddata"])video.addEventListener(event,paint);
  video.addEventListener("ended",()=>{if(!interacted&&run){video.hidden=true;still.hidden=false;draw(run.start_sim_s+run.peak_bilateral_media_s);}button.textContent="다시 재생";});
  new IntersectionObserver(entries=>{visible=entries[0].isIntersecting;if(!visible)video.pause();else intro();},
    {threshold:.08}).observe(figure);
  document.addEventListener("visibilitychange",()=>{if(document.hidden)video.pause();});
  select(tab);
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
