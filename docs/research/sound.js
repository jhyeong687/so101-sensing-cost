"use strict";
(() => {
  const audio = document.getElementById("recorded-sound");
  const time = document.getElementById("recorded-sim-time");
  const overlay = document.getElementById("sound-playhead");
  const origin = Number(audio.dataset.start);
  let axes, cursors = [], frame;

  function update() {
    const sim = origin + audio.currentTime;
    time.textContent = sim.toFixed(2) + " s";
    if (!axes) return;
    const [start, end] = axes.range_s;
    const fraction = Math.min(1, Math.max(0, (sim - start) / (end - start)));
    cursors.forEach((group, i) => {
      const [left, , width] = axes.panels[i];
      group.setAttribute("transform", "translate(" + (left + width * fraction) + " 0)");
    });
  }
  function animate() {
    update();
    if (!audio.paused && !audio.ended && !document.hidden) frame = requestAnimationFrame(animate);
  }
  function sync() { cancelAnimationFrame(frame); animate(); }
  for (const event of ["playing","pause","seeking","seeked","loadedmetadata","ended","ratechange"]) audio.addEventListener(event, sync);
  audio.addEventListener("timeupdate", update);
  document.addEventListener("visibilitychange", sync);
  const ns = "http://www.w3.org/2000/svg";
  fetch("data/sound-axes.json").then(response => {
    if (!response.ok) throw Error("plot geometry");
    return response.json();
  }).then(geometry => {
    axes = geometry;
    overlay.setAttribute("viewBox", axes.viewBox);
    cursors = axes.panels.map(([, top, , height]) => {
      const group = document.createElementNS(ns,"g");
      for (const [color, width] of [["#0b110e",3.3],["#dcff9c",1.6]]) {
        const line = document.createElementNS(ns,"line");
        line.setAttribute("y1",top); line.setAttribute("y2",top + height);
        line.setAttribute("stroke",color); line.setAttribute("stroke-width",width);
        group.append(line);
      }
      overlay.append(group); return group;
    });
    sync();
  }).catch(() => overlay.setAttribute("hidden",""));
  let loadingSource, selection = 0;
  function prepareSeeking() {
    if (audio.src.startsWith("blob:")) return loadingSource;
    if (audio.seekable.length && audio.seekable.end(0) >= audio.duration - 0.05) return;
    if (loadingSource) return loadingSource;
    loadingSource = (async () => {
      const response = await fetch(audio.src);
      if (!response.ok) throw Error("sound");
      const blob = await response.blob();
      const position = audio.currentTime, playing = !audio.paused, rate = audio.playbackRate;
      await new Promise((resolve,reject) => {
        const ready = () => { clean(); resolve(); };
        const fail = () => { clean(); reject(Error("audio")); };
        const clean = () => { audio.removeEventListener("loadedmetadata",ready); audio.removeEventListener("error",fail); };
        audio.addEventListener("loadedmetadata",ready); audio.addEventListener("error",fail);
        audio.src = URL.createObjectURL(blob); audio.load();
      });
      audio.currentTime = position;
      audio.playbackRate = rate;
      if (playing) await audio.play();
    })().catch(() => { loadingSource = null; });
    return loadingSource;
  }
  audio.addEventListener("loadeddata",prepareSeeking,{once:true});
  for (const button of document.querySelectorAll("[data-sound-time]")) {
    button.addEventListener("click", async () => {
      const active = ++selection;
      await prepareSeeking();
      if (active !== selection) return;
      audio.currentTime = Number(button.dataset.soundTime) - origin;
      update();
      try { await audio.play(); } catch { update(); }
    });
  }
})();
