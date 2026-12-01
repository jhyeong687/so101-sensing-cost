"use strict";

// These small clips must also seek correctly on local static servers without byte ranges.
async function fetchReplaySource(url) {
  const response=await fetch(url);
  if(!response.ok)throw new Error("영상 요청 실패 ("+response.status+")");
  const source=URL.createObjectURL(await response.blob());
  window.addEventListener("pagehide",event=>{if(!event.persisted)URL.revokeObjectURL(source);},{once:true});
  return source;
}

async function loadReplayMovie(video,url) {
  const source=await fetchReplaySource(url);
  await new Promise((resolve,reject)=>{
    video.addEventListener("loadeddata",resolve,{once:true});
    video.addEventListener("error",()=>reject(new Error("카메라 영상 형식")),{once:true});
    video.preload="auto";video.src=source;video.load();
  });
}

const thermalRgbRecordings=new Map();

async function loadThermalRgb(folder, frames) {
  if(!thermalRgbRecordings.has(folder)){
    const loading=(async()=>{
      const response=await fetch(folder+"aligned-rgb.json");
      if(!response.ok)throw new Error("Thermal RGB index unavailable");
      const {frames_s,tile_px:[w,h],columns}=await response.json();
      const atlas=new Image();
      atlas.src=folder+"aligned-rgb.webp";
      await atlas.decode();
      if(atlas.width!==columns*w || atlas.height!==Math.ceil(frames_s.length/columns)*h)
        throw new Error("Thermal RGB atlas dimensions do not match its index");
      return {atlas,frames_s,w,h,columns};
    })();
    thermalRgbRecordings.set(folder,loading);
    loading.catch(()=>thermalRgbRecordings.delete(folder));
  }
  const {atlas,frames_s,w,h,columns}=await thermalRgbRecordings.get(folder);
  if(frames.length!==frames_s.length || frames.some((frame,i)=>Math.abs((frame.thermal_t_s??frame.t)-frames_s[i])>1e-7))
    throw new Error("Thermal and RGB timestamps do not match");
  return (canvas,i)=>{
    if(canvas.width!==w || canvas.height!==h){canvas.width=w;canvas.height=h;}
    const ctx=canvas.getContext("2d");
    if(i<0)ctx.clearRect(0,0,w,h);
    else ctx.drawImage(atlas,i%columns*w,Math.floor(i/columns)*h,w,h,0,0,w,h);
  };
}

async function replayJson(url) {
  const response=await fetch(url);
  if(!response.ok)throw new Error("Recording unavailable: "+url);
  return response.json();
}

function loadReplayNear(element,load) {
  if(!("IntersectionObserver" in window)){load();return;}
  const observer=new IntersectionObserver(entries=>{
    if(entries.some(entry=>entry.isIntersecting)){observer.disconnect();load();}
  },{rootMargin:"64px 0px"});
  observer.observe(element);
}

function rememberReplay(parameter,value) {
  const url=new URL(location.href);
  if(url.searchParams.get(parameter)===value)return;
  url.searchParams.set(parameter,value);
  history.replaceState(history.state,"",url);
}
