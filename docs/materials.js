"use strict";

async function loadMaterials(){
  const get=id=>document.getElementById(id);
  const targets={force:get("mat-force-plot"),dent:get("mat-dent-plot"),wave:get("mat-wave-plot")};
  const state={trials:[],trial:null,index:0,playing:false,sound:false,raf:0,origin:0,wall:0};
  const recordings=new Map();
  let movie=null,field=null,paintField=null,selection=0;
  async function recording(id){
    const base="media/materials/"+id+"/";
    const video=document.createElement("video");video.muted=true;video.playsInline=true;
    video.setAttribute("aria-label","시료 파지 근접 영상");
    const [data]=await Promise.all([fetch(base+"field.json").then(r=>{if(!r.ok)throw Error("field");return r.json();}),
                                     loadReplayMovie(video,base+"motion.mp4")]);
    return {video,data};
  }
  const audio=new Audio();audio.preload="metadata";
  let cursors=[], sectorCells=[], sampleTime=0, sampleIndex=-1, forceMax=1, dentMax=1,waveMax=1;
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
  function drawTraces(){
    const trial=state.trial, series=trial.series||trial.frames, end=duration();
    for(const plot of Object.values(targets))installPlot(plot);
    function line(plot,color,path,max){
      const points=series.map(f=>{
        const value=path(f);return Number.isFinite(value)?(440*f.t/end).toFixed(2)+","+(79-74*value/max).toFixed(2):null;
      }).filter(Boolean).join(" ");
      if(points)svg(plot,"polyline",{points,fill:"none",stroke:color,"stroke-width":1.6,"vector-effect":"non-scaling-stroke"});
    }
    line(targets.force,"#a4dc55",f=>f.pad_N[0],forceMax);line(targets.force,"#73bdc8",f=>f.pad_N[1],forceMax);
    const hasDent=series.some(f=>Number.isFinite(f.dent_mm));
    get("mat-na").hidden=hasDent;
    if(hasDent){line(targets.dent,"#e6be74",f=>f.dent_mm,dentMax);line(targets.dent,"#d594b6",f=>f.residual_mm,dentMax);}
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
    get("mat-force-axis").textContent="0–"+forceMax+" N · "+numTime(end)+" s";
    get("mat-dent-axis").textContent=hasDent?"0–"+dentMax+" mm · "+numTime(end)+" s":"—";
    get("mat-wave-axis").textContent="±"+waveMax.toPrecision(2)+" FS · "+numTime(end)+" s";
    get("mat-rate").textContent=(trial.sample_rate_Hz/1000)+" kHz";
  }
  function numTime(t){return t.toFixed(2);}
  function moveCursor(t){const px=Math.min(439,Math.max(1,440*t/duration()));cursors.forEach(c=>{c.setAttribute("x1",px);c.setAttribute("x2",px);});}
  function lastAt(records,t){
    let low=0,high=records.length-1;
    while(low<high){
      const mid=Math.ceil((low+high)/2);
      if(records[mid].t<=t+1e-7)low=mid;else high=mid-1;
    }
    return low;
  }
  function drawTime(t,force=false){
    const trial=state.trial;
    sampleTime=Math.min(duration(),Math.max(0,t));
    const frameIndex=lastAt(trial.frames,sampleTime),frame=trial.frames[frameIndex];
    if(force||frameIndex!==state.index){
      state.index=frameIndex;
      get("mat-heat").src=frame.thermal;

      get("mat-heat-time").textContent=numTime(frame.thermal_t_s)+" s";
      get("mat-temp").textContent=Array.isArray(frame.thermal_range_C)?frame.thermal_range_C.map(v=>v.toFixed(1)).join("–")+" °C":"";
    }
    const series=trial.series||trial.frames;
    const next=lastAt(series,sampleTime),sample=series[next];
    if(force||next!==sampleIndex){
      sampleIndex=next;
      get("mat-image-time").textContent=numTime(Math.floor(sample.t*50+1e-6)/50)+" s";
      const pads=field.rows[next];
      paintField(pads,forceTotals(pads));
      get("mat-field-time").textContent=numTime(sample.t)+" s";
      meter("mat-l",sample.pad_N[0],"N",2);meter("mat-r",sample.pad_N[1],"N",2);
      meter("mat-dent",sample.dent_mm,"mm",2);meter("mat-residual",sample.residual_mm,"mm",2);
      meter("mat-db",sample.audio_rms_dbfs,"dBFS",1);
      for(const [key,field,unit] of [["mat-rise","plastic_rise_mK","mK"],["mat-heat-work","plastic_heat_mJ","mJ"]]){
        const value=sample[field];
        meter(key,value,unit,Number.isFinite(value)&&value!==0 ? Math.min(6,Math.max(2,2-Math.floor(Math.log10(Math.abs(value))))) : 2);
        if(trial.sample==="can" && !Number.isFinite(value))get(key).textContent="미산출";
      }
      const sectors=sample.sectors_mm;
      get("mat-sectors").hidden=!Array.isArray(sectors);
      if(Array.isArray(sectors))sectors.forEach((depth,i)=>{
        const cell=sectorCells[i];const t=Math.max(0,Math.min(1,depth/dentMax));
        cell.children[1].textContent=depth.toFixed(2);
        cell.style.setProperty("--sector-intensity",t);
        cell.title="구간 "+(i+1)+" · "+depth.toFixed(4)+" mm";
      });
    }
    get("mat-time").value=sampleTime;
    get("mat-time").setAttribute("aria-valuetext",numTime(sampleTime)+"초");
    get("mat-clock").textContent=numTime(sampleTime)+" / "+numTime(duration())+" s";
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
  async function choose(trial){
    const ticket=++selection;
    const previous=state.trial?sampleTime:null;
    pause();
    get("mat-body").hidden=true;
    get("mat-loading").textContent="시료 기록을 읽는 중입니다.";get("mat-loading").hidden=false;
    if(!recordings.has(trial.id))recordings.set(trial.id,recording(trial.id));
    let source;
    try { source=await recordings.get(trial.id); }
    catch {recordings.delete(trial.id);if(ticket===selection)get("mat-loading").textContent="시료 기록을 열 수 없습니다. 시료 이름을 눌러 다시 여세요.";return;}
    if(ticket!==selection)return;
    movie=source.video;field=source.data;state.trial=trial;audio.src=trial.wav;
    get("mat-camera").replaceChildren(movie);
    movie.onended=()=>{drawTime(duration(),true);pause();};
    const plot=get("mat-field");plot.replaceChildren();
    paintField=makeForceField(plot,field.taxel_xyz_mm,6);
    get("mat-body").hidden=false;get("mat-loading").hidden=true;
    state.sound=false;get("mat-sound").setAttribute("aria-pressed","false");get("mat-sound").textContent="소리 듣기";
    const tabs=document.querySelectorAll("[data-material]");tabs.forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.material===trial.id)));
    get("mat-time").max=duration();get("mat-time").step=1/(trial.tactile_Hz||100);get("mat-wave-file").href=trial.wav;
    if(trial.raw){get("mat-raw-file").hidden=false;get("mat-raw-file").href=trial.raw;}else{get("mat-raw-file").hidden=true;}
    const isDent=trial.frames.some(f=>Number.isFinite(f.dent_mm));
    get("mat-detail").textContent=isDent?"MuJoCo 시뮬레이션 · 캔 외피 모델에서 계산한 순간 및 잔류 변형":"MuJoCo 시뮬레이션 · 바이알은 강체로 모델링한 기록";
    get("mat-detail").append(" · 오디오는 모터와 접촉의 합성 신호");
    drawTraces();
    const peak=trial.series.reduce((best,f,i,all)=>Math.max(...f.pad_N)>Math.max(...all[best].pad_N)?i:best,0);
    const at=Math.min(duration(),Number.isFinite(previous)?previous:trial.series[peak].t);
    movie.currentTime=at;drawTime(at,true);
  }
  try{
    const response=await fetch("media/materials/index.json");if(!response.ok)throw Error("index");
    const catalog=await response.json();state.trials=catalog.trials;
    if(!Array.isArray(state.trials)||!state.trials.length||!state.trials.every(t=>t.frames?.length))throw Error("no frames");
    let fMax=0,dMax=0,aMax=0;
    for(const trial of state.trials){
      for(const record of trial.series||trial.frames){fMax=Math.max(fMax,...record.pad_N);dMax=Math.max(dMax,record.dent_mm||0,record.residual_mm||0);}
      for(const p of trial.waveform||[])aMax=Math.max(aMax,Math.abs(p));
      const tab=document.createElement("button");tab.dataset.material=trial.id;tab.textContent=trial.label;
      tab.addEventListener("click",()=>choose(trial));get("mat-trials").append(tab);
    }
    forceMax=Math.max(1,Math.ceil(fMax));dentMax=Math.max(.1,Math.ceil(dMax*10)/10);waveMax=aMax||1;
    get("mat-body").hidden=false;get("mat-loading").hidden=true;
    for(let i=0;i<12;i++){
      const cell=document.createElement("div"),idx=document.createElement("small"),val=document.createElement("b");
      idx.textContent="#"+String(i+1);cell.append(idx,val);get("mat-sector-list").append(cell);sectorCells.push(cell);
    }
    await choose(state.trials.find(t=>/strong|강/i.test(t.id+" "+t.label))||state.trials[0]);
  }catch{
    get("mat-loading").textContent="시료 계측 데이터를 불러올 수 없습니다. 연결을 확인하고 페이지를 다시 여세요.";return;
  }
  get("mat-time").addEventListener("input",()=>{pause();const t=Number(get("mat-time").value);movie.currentTime=t;drawTime(t);syncSound(t);});
  get("mat-play").addEventListener("click",()=>state.playing?pause():start());
  get("mat-sound").addEventListener("click",()=>{
    state.sound=!state.sound;get("mat-sound").setAttribute("aria-pressed",String(state.sound));get("mat-sound").textContent=state.sound?"소리 끄기":"소리 듣기";
    if(!state.sound)audio.pause();else if(!state.playing)start();else syncSound(sampleTime);
  });
  document.addEventListener("visibilitychange",()=>{if(document.hidden)pause();});
}
loadMaterials();
