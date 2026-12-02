"use strict";

async function loadMaterials(){
  const get=id=>document.getElementById(id);
  const targets={force:get("mat-force-plot"),dent:get("mat-dent-plot"),wave:get("mat-wave-plot")};
  const state={trial:null,index:0,playing:false,sound:false,raf:0};
  const recordings=new Map();
  let movie=null,field=null,paintField=null,paintThermal=null,selection=0;
  const extraTrials=[
    {id:"can-long", label:"금속 캔 · 15초", sample:"can", index:"media/materials/can-long.json", preview:5.5},
    {id:"warming", label:"시험지 · 34 °C 도달", sample:"strip", preview:3.77},
    {id:"below", label:"시험지 · 온도 미도달", sample:"strip", preview:11.77},
    {id:"dropper", label:"스포이드 분주", sample:"dropper", preview:1.86},
    {id:"transport", label:"따뜻한 통 이송", sample:"transport", preview:4.45},
  ];
  async function recording(entry){
    const base="media/materials/"+entry.id+"/";
    const trial=entry.index||entry.preview!==undefined?
      {...await replayJson(entry.index||base+"panel.json"),...entry}:entry;
    const video=document.createElement("video");
    video.muted=true;
    video.playsInline=true;
    video.setAttribute("aria-label",trial.label+" 근접 영상");
    const fieldData=trial.rows?trial:replayJson(trial.field_file||base+"field.json");
    const rgbFolder=trial.camera_atlas?"media/monitor/can-sensors/":base;
    const [data,paintRgb]=await Promise.all([
      fieldData,
      loadThermalRgb(rgbFolder,trial.frames).catch(error=>{console.warn("Thermal RGB unavailable",error);return null;}),
      loadReplayMovie(video,trial.movie||base+"motion.mp4"),
    ]);
    if(data.rows.length!==(trial.series||trial.frames).length)throw new Error("Camera and sensor index mismatch");
    return {video,data,trial,paintRgb};
  }
  const audio=new Audio();audio.preload="metadata";
  const syncAudioRate=()=>document.dispatchEvent(new CustomEvent("study-attach-media",{detail:audio}));
  audio.addEventListener("loadedmetadata",syncAudioRate);
  document.addEventListener("study-speed-change",syncAudioRate);
  let cursors=[], sectorCells=[], sampleTime=0, sampleIndex=-1, comparisonScale={force:1,dent:.1,wave:0};
  function svg(parent,name,attrs){
    const node=document.createElementNS("http://www.w3.org/2000/svg",name);
    for(const [k,v] of Object.entries(attrs))node.setAttribute(k,v);
    parent.append(node);return node;
  }
  function duration(){return state.trial.duration_s??state.trial.frames.at(-1).t;}
  function meter(key,value,unit,digits){
    const el=get(key);el.replaceChildren();el.classList.toggle("na",!Number.isFinite(value));
    if(!Number.isFinite(value)){el.textContent="해당 없음";return;}
    el.append(document.createTextNode(value.toFixed(digits)+" "));
    const u=document.createElement("em");u.textContent=unit;el.append(u);
  }
  function pause(){
    cancelAnimationFrame(state.raf);state.playing=false;movie?.pause();audio.pause();get("mat-play").textContent="재생";
  }
  function installPlot(plot){
    plot.replaceChildren();
    [5,42,79].forEach(y=>svg(plot,"line",{x1:0,x2:440,y1:y,y2:y,stroke:"#2c3b2e","stroke-width":1}));
  }
  function trialScale(trial) {
    const series=trial.series||trial.frames;
    return {
      force:Math.max(1,Math.ceil(series.reduce((best,row)=>Math.max(best,...row.pad_N),0))),
      dent:Math.max(.1,Math.ceil(10*series.reduce((best,row)=>Math.max(best,row.dent_mm||0,row.residual_mm||0),0))/10),
      wave:Math.max(0,...(trial.waveform||[]).map(Math.abs)),
    };
  }
  const configurations={
    strip:{heading:"요청한 용액 온도", labels:["마지막 열 판독","누적 담금 시간"],
      detail:"열화상은 4 Hz 전체 기록입니다. 그래프와 수치는 스킬북이 열을 요청했을 때 받은 온도입니다."},
    dropper:{heading:"스포이드 버튼 이동량",labels:["양쪽 버튼 이동량","한 방울 상태"],
      detail:"두 버튼의 실제 이동량과 물방울의 방출·종이 접촉 시점을 표시합니다."},
    transport:{heading:"따뜻한 통의 높이 변화",labels:["통의 높이 변화",""],
      detail:"트레이로 옮긴 통의 높이 변화입니다. 0 mm는 처음 작업대에 놓인 위치입니다."},
  };
  function drawTraces(){
    const trial=state.trial, series=trial.series||trial.frames, end=duration();
    const scale=trialScale(trial);
    const forceMax=Math.max(comparisonScale.force,scale.force),dentMax=Math.max(comparisonScale.dent,scale.dent);
    const waveMax=Math.max(comparisonScale.wave,scale.wave)||1;
    for(const plot of Object.values(targets))installPlot(plot);
    function line(plot,color,path,max,records=series){
      const points=records.map(f=>{
        const value=path(f);return Number.isFinite(value)?(440*f.t/end).toFixed(2)+","+(79-74*value/max).toFixed(2):null;
      }).filter(Boolean).join(" ");
      if(points)svg(plot,"polyline",{points,fill:"none",stroke:color,"stroke-width":1.6,"vector-effect":"non-scaling-stroke"});
    }
    line(targets.force,"#a4dc55",f=>f.pad_N[0],forceMax);line(targets.force,"#73bdc8",f=>f.pad_N[1],forceMax);
    const plot=targets.dent;
    const config=configurations[trial.sample];
    const hasDent=trial.sample==="can";
    get("mat-task-plot-title").textContent=config?.heading||"시료의 변형";
    get("mat-task-keys").hidden=!hasDent;
    get("mat-na").hidden=hasDent||Boolean(config);
    let axis="—";
    if(hasDent){
      line(plot,"#e6be74",f=>f.dent_mm,dentMax);
      line(plot,"#d594b6",f=>f.residual_mm,dentMax);
      axis="0–"+dentMax+" mm";
      if(Number.isFinite(trial.marks?.yield))markEvent(plot,trial.marks.yield,"첫 잔류 변형");
    }else if(trial.sample==="strip"){
      // Every dot is a returned thermal observation, shifted onto the movie clock.
      const start=series[0].sim_t_s;
      const observed=new Map();
      for(const row of series){
        if(Number.isFinite(row.observed_C))observed.set(row.thermal_t_s,{t:row.thermal_t_s-start,c:row.observed_C});
      }
      const min=24,max=36, span=max-min, threshold=trial.marks.temperature_threshold_C;
      const thresholdY=79-74*(threshold-min)/span;
      svg(plot,"line",{x1:0,x2:440,y1:thresholdY,y2:thresholdY,stroke:"#e6be74","stroke-dasharray":"4 4"});
      line(plot,"#a4dc55",f=>f.c-min,span,[...observed.values()]);
      for(const {t,c} of observed.values())svg(plot,"circle",{cx:440*t/end,cy:79-74*(c-min)/span,r:2,fill:"#b9eb7c"});
      if(Number.isFinite(trial.marks.trigger))markEvent(plot,trial.marks.trigger,"진행 결정");
      axis=min+"–"+max+" °C · 기준 "+threshold+" °C";
    }else if(config){
      const key=trial.sample==="dropper"?"squeeze_mm":"lift_mm";
      const min=trial.sample==="dropper"?0:-2;
      const max=Math.ceil(Math.max(1,...series.map(row=>row[key])));
      line(plot,"#e6be74",f=>f[key]-min,max-min);
      if(trial.sample==="dropper")markEvent(plot,trial.marks.landing,"종이 접촉");
      axis=min+"–"+max+" mm";
    }
    function markEvent(target,t,label){
      const x=440*t/end;
      svg(target,"line",{x1:x,x2:x,y1:0,y2:84,stroke:"#8c9b91","stroke-dasharray":"3 4"});
      svg(target,"text",{x:x+5,y:15,class:"mat-mark"}).textContent=label;
    }
    const peaks=trial.waveform||[];
    const path=[];
    for(let i=0;i<440;i++){
      let amplitude=0;const from=Math.floor(i*peaks.length/440),to=Math.min(peaks.length,Math.max(from+1,Math.floor((i+1)*peaks.length/440)));
      for(let j=from;j<to;j++)amplitude=Math.max(amplitude,Math.abs(peaks[j]));
      const h=37*amplitude/waveMax;
      path.push("M"+i+" "+(42-h).toFixed(1)+"v"+(h*2).toFixed(1));
    }
    if(peaks.length)svg(targets.wave,"path",{d:path.join(""),stroke:"#95ad8c",fill:"none","stroke-width":1});
    cursors=Object.values(targets).map(plot=>svg(plot,"line",{x1:0,x2:0,y1:0,y2:84,stroke:"#f1f5d5","stroke-width":1.25,"vector-effect":"non-scaling-stroke"}));
    const times=displayTime(0)+"–"+displayTime(end)+" s";
    get("mat-force-axis").textContent="0–"+forceMax+" N · "+times;
    get("mat-dent-axis").textContent=axis+" · "+times;
    get("mat-wave-axis").textContent="±"+waveMax.toPrecision(2)+" FS · "+times;
    get("mat-rate").textContent=(trial.sample_rate_Hz/1000)+" kHz";
  }
  function numTime(t){return t.toFixed(2);}
  function displayTime(t){return numTime(t+(state.trial.series?.[0]?.sim_t_s||0));}
  function moveCursor(t){const px=Math.min(439,Math.max(1,440*t/duration()));cursors.forEach(c=>{c.setAttribute("x1",px);c.setAttribute("x2",px);});}
  function lastAt(records,t){
    let low=0,high=records.length-1;
    while(low<high){
      const mid=Math.ceil((low+high)/2);
      if(records[mid].t<=t+1e-7)low=mid;else high=mid-1;
    }
    return low;
  }
  function setCamera(view){
    const aligned=view==="thermal" && Boolean(paintThermal);
    get("mat-body").dataset.camera=aligned?"thermal":"close";
    for(const button of document.querySelectorAll("[data-material-view]")){
      button.disabled=button.dataset.materialView==="thermal"&&!paintThermal;
      button.setAttribute("aria-pressed",String(button.dataset.materialView===(aligned?"thermal":"close")));
    }
    get("mat-camera-title").textContent=aligned?"같은 시야 RGB":"작업 카메라";
    get("mat-camera-source").textContent=aligned?"가상 RGB · 4 Hz":"근접 · 50 fps";
    get("mat-camera-note").textContent=aligned
      ?"RGB와 열화상은 고정된 열 센서 위치에서 같은 0.25초 시점을 보여줍니다."
      :"근접 영상은 별도 카메라에서 50 fps로 재생됩니다. 열화상은 고정된 시야를 유지합니다.";
    drawTime(sampleTime,true);
  }
  function drawTime(t,force=false){
    const trial=state.trial;
    sampleTime=Math.min(duration(),Math.max(0,t));
    const frameIndex=sampleTime<trial.frames[0].t-1e-7?-1:lastAt(trial.frames,sampleTime);
    const frame=trial.frames[frameIndex];
    const aligned=get("mat-body").dataset.camera==="thermal";
    if(force||frameIndex!==state.index){
      state.index=frameIndex;
      const available=Boolean(frame);
      const note=get("mat-heat-note");
      const strip=trial.sample==="strip";
      const clear=Number.isFinite(frame?.cup_apparent_C);
      note.hidden=!strip||!available;
      for(const id of ["mat-cup-roi","mat-rgb-roi"]){
        const region=get(id);
        region.toggleAttribute("hidden",!strip||!available||(id==="mat-rgb-roi"&&!aligned));
        region.classList.toggle("obscured",!clear);
      }
      if(aligned){
        paintThermal(get("mat-aligned-rgb"),frameIndex);
        get("mat-image-time").textContent=available?displayTime(frame.thermal_t_s)+" s":"—";
      }
      note.classList.toggle("obscured",!clear);
      note.textContent=clear?"현재 용액 표면 "+numTime(frame.cup_apparent_C)+" °C":"컵 가림 · 온도 판독 불가";
      get("mat-heat").hidden=!available;
      get("mat-heat-empty").hidden=available;
      get("mat-heat-time").textContent=available?displayTime(frame.thermal_t_s)+" s":"—";
      get("mat-temp").textContent=available&&!strip?
        "화면 범위 "+frame.thermal_range_C.map(v=>v.toFixed(1)).join("–")+" °C":"";
      if(available)get("mat-heat").src=frame.thermal;
    }
    const series=trial.series||trial.frames;
    const next=lastAt(series,sampleTime),sample=series[next];
    if(force||next!==sampleIndex){
      sampleIndex=next;
      if(!aligned)get("mat-image-time").textContent=displayTime(Math.floor(sample.t*50+1e-6)/50)+" s";
      const pads=field.rows[next];
      paintField(pads,forceTotals(pads));
      get("mat-field-time").textContent=displayTime(sample.t)+" s";
      meter("mat-l",sample.pad_N[0],"N",2);meter("mat-r",sample.pad_N[1],"N",2);
      const sampleType=trial.sample;
      if(sampleType==="strip"){
        meter("mat-dent",sample.observed_C,"°C",2);
        meter("mat-residual",sample.immersion_s,"s",2);
      }else if(sampleType==="dropper"){
        meter("mat-dent",sample.squeeze_mm,"mm",2);
        const status=get("mat-residual");
        status.classList.add("na");
        status.textContent=sample.landed?"종이에 도착":sample.released?"낙하 중":"분주 전";
      }else if(sampleType==="transport"){
        meter("mat-dent",sample.lift_mm,"mm",2);
      }else{
        meter("mat-dent",sample.dent_mm,"mm",2);
        meter("mat-residual",sample.residual_mm,"mm",2);
      }
      get("mat-phase-row").hidden=!sample.phase;
      const readout=Number.isFinite(sample.thermal_t_s)?
        " · 마지막 열 판독 "+numTime(sample.thermal_t_s)+" s":"";
      get("mat-phase").textContent=(sample.phase||"")+readout;
      meter("mat-db",sample.audio_rms_dbfs,"dBFS",1);
      if(!get("mat-plastic").hidden){
        for(const [key,metric,unit] of [["mat-rise","plastic_rise_mK","mK"],["mat-heat-work","plastic_heat_mJ","mJ"]]){
          const value=sample[metric];
          meter(key,value,unit,Number.isFinite(value)&&value!==0 ? Math.min(6,Math.max(2,2-Math.floor(Math.log10(Math.abs(value))))) : 2);
          if(!Number.isFinite(value))get(key).textContent="미산출";
        }
      }
      const sectors=sample.sectors_mm;
      get("mat-sectors").hidden=!Array.isArray(sectors);
      if(Array.isArray(sectors))sectors.forEach((depth,i)=>{
        const cell=sectorCells[i];const t=Math.max(0,Math.min(1,depth/comparisonScale.dent));
        cell.children[1].textContent=depth.toFixed(2);
        cell.style.setProperty("--sector-intensity",t);
        cell.title="구간 "+(i+1)+" · "+depth.toFixed(4)+" mm";
      });
    }
    get("mat-time").value=sampleTime;
    get("mat-time").setAttribute("aria-valuetext",displayTime(sampleTime)+"초");
    get("mat-clock").textContent=displayTime(sampleTime)+" / "+displayTime(duration())+" s";
    moveCursor(sampleTime);
  }
  function tick(now){
    if(!state.playing)return;
    const t=movie.currentTime;
    if(t>=duration()){drawTime(duration());pause();return;}
    drawTime(t);
    state.raf=requestAnimationFrame(tick);
  }
  function syncSound(t){
    if(state.trial.audio_in_movie){movie.muted=!state.sound;return;}
    if(!state.sound)return;
    audio.currentTime=t;
    if(state.playing)audio.play().catch(()=>{
      state.sound=false;get("mat-sound").setAttribute("aria-pressed","false");get("mat-sound").textContent="소리 듣기";
    });
  }
  async function start(){
    if(!movie)return;
    if(sampleTime>=duration()-.001){movie.currentTime=0;drawTime(0);}
    state.playing=true;get("mat-play").textContent="일시정지";
    try {await movie.play();if(state.playing){syncSound(movie.currentTime);state.raf=requestAnimationFrame(tick);}}
    catch {pause();}
  }
  async function choose(entry,remember=false){
    const ticket=++selection;
    const previous=state.trial?sampleTime:null;
    pause();
    get("mat-body").hidden=true;
    get("mat-loading").textContent="시료 기록을 읽는 중입니다.";get("mat-loading").hidden=false;
    if(!recordings.has(entry.id))recordings.set(entry.id,recording(entry));
    let source;
    try { source=await recordings.get(entry.id); }
    catch {recordings.delete(entry.id);if(ticket===selection)get("mat-loading").textContent="시료 기록을 열 수 없습니다. 시료 이름을 눌러 다시 여세요.";return;}
    if(ticket!==selection)return;
    const {trial}=source;
    if(remember)rememberReplay("material",trial.id);
    movie=source.video;field=source.data;state.trial=trial;paintThermal=source.paintRgb;
    if(!trial.audio_in_movie)audio.src=trial.wav;
    const camera=get("mat-camera");
    camera.classList.toggle("mat-atlas",Boolean(trial.camera_atlas));
    camera.replaceChildren(movie);
    movie.muted=true;
    movie.onended=()=>{drawTime(duration(),true);pause();};
    const plot=get("mat-field");plot.replaceChildren();
    paintField=makeForceField(plot,field.taxel_xyz_mm,6);
    get("mat-body").hidden=false;get("mat-loading").hidden=true;
    state.sound=false;get("mat-sound").setAttribute("aria-pressed","false");get("mat-sound").textContent="소리 듣기";
    const tabs=document.querySelectorAll("[data-material]");tabs.forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.material===trial.id)));
    get("mat-time").max=duration();get("mat-time").step=1/(trial.tactile_Hz||100);get("mat-wave-file").href=trial.wav;
    if(trial.raw){get("mat-raw-file").hidden=false;get("mat-raw-file").href=trial.raw;}else{get("mat-raw-file").hidden=true;}
    const isDent=trial.sample==="can";
    const config=configurations[trial.sample];
    get("mat-label-a").textContent=config?.labels[0]||"외피 변형 깊이";
    get("mat-label-b").textContent=config?.labels[1]||"잔류 변형";
    get("mat-label-b").parentElement.hidden=trial.sample==="transport";
    get("mat-plastic").hidden=!isDent;
    get("mat-data-file").href=trial.data||"media/materials/index.json";
    const log=get("mat-decisions");
    const decisions=trial.id==="transport"?"media/materials/transport/decisions.json":
      ["strip","dropper"].includes(trial.sample)?"media/lab-tasks/"+trial.id+".json":null;
    log.hidden=!decisions;
    if(decisions)log.href=decisions;
    get("mat-thermal-jumps").hidden=!Number.isFinite(trial.marks?.trigger);
    get("mat-detail").textContent=config?.detail||(isDent?"MuJoCo 시뮬레이션 · 캔 외피 모델에서 계산한 순간 및 잔류 변형":"MuJoCo 시뮬레이션 · 바이알은 강체로 모델링한 기록");
    get("mat-detail").append(" · 오디오는 모터와 접촉의 합성 신호");
    drawTraces();
    const peak=trial.series.reduce((best,f,i,all)=>Math.max(...f.pad_N)>Math.max(...all[best].pad_N)?i:best,0);
    const at=Math.min(duration(),trial.preview??(Number.isFinite(previous)?previous:trial.series[peak].t));
    movie.currentTime=at;sampleTime=at;setCamera("thermal");
  }
  function seek(t) {
    if(!movie)return;
    t=Number((t*(state.trial.tactile_Hz||100)).toFixed(0))/(state.trial.tactile_Hz||100);
    pause();
    movie.currentTime=t;
    drawTime(t);
    syncSound(t);
  }
  document.querySelectorAll("[data-material-view]").forEach(button=>{
    button.addEventListener("click",()=>{if(movie)setCamera(button.dataset.materialView);});
  });
  get("mat-time").addEventListener("input",()=>seek(Number(get("mat-time").value)));
  get("mat-evidence").addEventListener("click",()=>seek(state.trial.marks.trigger+.02));
  get("mat-dip").addEventListener("click",()=>seek(state.trial.marks.immersion+.65));
  get("mat-read-strip").addEventListener("click",()=>{
    const sample=state.trial.series.find(row=>row.phase==="색 변화 확인");
    seek(sample.t+.05);
  });
  get("mat-play").addEventListener("click",()=>state.playing?pause():start());
  get("mat-sound").addEventListener("click",()=>{
    if(!movie)return;
    state.sound=!state.sound;get("mat-sound").setAttribute("aria-pressed",String(state.sound));get("mat-sound").textContent=state.sound?"소리 끄기":"소리 듣기";
    if(state.trial.audio_in_movie)movie.muted=!state.sound;
    if(!state.sound)audio.pause();else if(!state.playing)start();else syncSound(sampleTime);
  });
  document.addEventListener("visibilitychange",()=>{if(document.hidden)pause();});
  try{
    const {trials}=await replayJson("media/materials/index.json");
    if(!Array.isArray(trials)||!trials.length||!trials.every(t=>t.frames?.length))throw Error("No recordings");
    for(const trial of trials){
      const scale=trialScale(trial);
      for(const axis of Object.keys(scale))comparisonScale[axis]=Math.max(comparisonScale[axis],scale[axis]);
    }
    function addTabs(label,entries) {
      const group=document.createElement("div");
      group.className="mat-tab-group";
      const heading=document.createElement("span");
      heading.textContent=label;
      group.append(heading);
      for(const entry of entries){
        const tab=document.createElement("button");
        tab.type="button";tab.dataset.material=entry.id;tab.textContent=entry.label;
        tab.setAttribute("aria-pressed","false");
        tab.addEventListener("click",()=>choose(entry,true));
        group.append(tab);
      }
      get("mat-trials").append(group);
    }
    addTabs("시료 파지",[...trials,extraTrials[0]]);
    addTabs("작업 시연",extraTrials.slice(1));
    for(let i=0;i<12;i++){
      const cell=document.createElement("div"),idx=document.createElement("small"),val=document.createElement("b");
      idx.textContent="#"+String(i+1);cell.append(idx,val);get("mat-sector-list").append(cell);sectorCells.push(cell);
    }
    const requested=new URLSearchParams(location.search).get("material");
    await choose([...trials,...extraTrials].find(t=>t.id===requested)||trials.find(t=>t.id==="can-strong")||trials[0]);
  }catch{
    get("mat-loading").textContent="시료 계측 데이터를 불러올 수 없습니다. 연결을 확인하고 페이지를 다시 여세요.";return;
  }

}
if(location.hash==="#materials" || new URLSearchParams(location.search).has("material"))loadMaterials();
else loadReplayNear(document.getElementById("materials"),loadMaterials);
