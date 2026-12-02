"use strict";
(() => {
  const figure = document.querySelector(".pilot-run");
  const tabs = [...figure.querySelectorAll(".run-tabs a")];
  const still = document.getElementById("pilot-still");
  const video = document.getElementById("pilot-video");
  const button = document.getElementById("pilot-preview");
  const watch = document.getElementById("pilot-watch");
  const time = document.getElementById("pilot-time");
  let current = tabs[0], requested = current;
  function peakLabel(){time.textContent = "선택 관측 · 양손 접촉 최대 · " + current.dataset.time + " s";}
  function reset(){
    video.pause();video.hidden=true;still.hidden=false;
    video.removeAttribute("src");video.load();button.textContent="동작 재생";peakLabel();
  }
  for(const tab of tabs) tab.addEventListener("click", async event => {
    if(event.metaKey||event.ctrlKey||event.altKey||event.shiftKey)return;
    event.preventDefault();requested=tab;
    const preview=new Image();preview.src=tab.dataset.source;
    try {await preview.decode();} catch {if(requested===tab)location.assign(tab.href);return;}
    if(requested!==tab)return;
    current=tab;still.src=preview.src;still.alt=tab.dataset.alt;reset();
    for (const item of tabs) {
      if(item===tab)item.setAttribute("aria-current","true");else item.removeAttribute("aria-current");
    }
    watch.href=tab.href;document.getElementById("pilot-name").textContent=tab.dataset.title;
  });
  button.addEventListener("click", async () => {
    if(!video.paused){video.pause();return;}
    const tab=current;
    if(!video.getAttribute("src")) video.src=tab.dataset.source.replace("poster.webp","episode.mp4");
    if(video.ended)video.currentTime=0;
    try {await video.play();} catch {if(current===tab && video.error)location.assign(watch.href);}
  });
  video.addEventListener("playing",()=>{video.hidden=false;still.hidden=true;button.textContent="일시 정지";});
  video.addEventListener("pause",()=>{button.textContent=video.ended?"다시 재생":"동작 재생";});
  video.addEventListener("timeupdate",()=>{if(!video.hidden)time.textContent="선택 관측 · MuJoCo "+(0.25+video.currentTime).toFixed(2)+" s";});
  video.addEventListener("ended",()=>{button.textContent="다시 재생";});
})();
