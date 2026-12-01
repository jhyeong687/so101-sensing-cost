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
