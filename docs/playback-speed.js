"use strict";
(() => {
  const speeds = [0.25, 0.5, 1, 1.5, 2, 4, 8, 16];
  let rate = 1;
  try {
    const stored = Number(localStorage.getItem("sensor-film-speed"));
    if (speeds.includes(stored)) rate = stored;
  } catch {}
  function apply(media) {
    if (media instanceof HTMLMediaElement) {
      media.defaultPlaybackRate = rate;
      media.playbackRate = rate;
    }
  }
  document.addEventListener("loadedmetadata", event => apply(event.target), true);
  document.addEventListener("play", event => apply(event.target), true);
  document.querySelectorAll("video,audio").forEach(apply);
  // The specimen replay keeps a separate synchronized WAV element off screen.
  document.addEventListener("study-attach-media", event => apply(event.detail));
  const controls = [];
  for (const host of document.querySelectorAll("[data-speed-control]")) {
    const label = document.createElement("label");
    label.className = "film-speed";
    label.append("재생 속도 ");
    const select = document.createElement("select");
    select.setAttribute("aria-label", host.dataset.speedControl + " 재생 속도");
    for (const speed of speeds) select.add(new Option(speed + "×", String(speed)));
    select.value = String(rate);
    select.addEventListener("change", () => {
      rate = Number(select.value);
      try { localStorage.setItem("sensor-film-speed", String(rate)); } catch {}
      for (const other of controls) other.value = String(rate);
      document.querySelectorAll("video,audio").forEach(apply);
      document.dispatchEvent(new Event("study-speed-change"));
    });
    controls.push(select);
    label.append(select);
    host.append(label);
  }
})();
