"use strict";

(() => {
  const gallery = document.querySelector(".task-gallery");
  const clips = [...gallery.querySelectorAll("video")];
  const toggle = document.getElementById("preview-motion");
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
  let enabled = !reducedMotion.matches;
  let visible = false;

  function update() {
    const play = enabled && visible && !document.hidden;
    for (const clip of clips) {
      if (!play) {
        clip.pause();
        continue;
      }
      if (!clip.hasAttribute("src")) clip.src = clip.dataset.src;
      clip.play().catch(() => {});
    }
    toggle.textContent = enabled ? "미리보기 정지" : "미리보기 재생";
  }

  new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    update();
  }, {threshold: 0.15}).observe(gallery.querySelector("nav"));
  toggle.hidden = false;
  toggle.addEventListener("click", () => {
    enabled = !enabled;
    update();
  });
  document.addEventListener("visibilitychange", update);
  reducedMotion.addEventListener("change", () => {
    enabled = !reducedMotion.matches;
    update();
  });

  const film = document.querySelector(".matched-film video");
  const cues = document.querySelector(".match-cues");
  const narrow = matchMedia("(max-width: 600px)");
  let pendingSeek = null;
  let resumeOnLoad = false;
  film.addEventListener("loadedmetadata", () => {
    if (pendingSeek !== null) film.currentTime = Math.min(pendingSeek, film.duration);
    pendingSeek = null;
    if (resumeOnLoad) film.play().catch(() => {});
    resumeOnLoad = false;
  });
  cues.hidden = false;
  for (const cue of cues.querySelectorAll("button")) {
    cue.addEventListener("click", () => {
      film.pause();
      resumeOnLoad = false;
      // The first video frame represents 0.25 s of simulation; show the
      // first 25 fps frame at or after the measured event.
      const time = Math.ceil((Number(cue.dataset.simTime) - .25) * 25) / 25;
      if (film.readyState >= HTMLMediaElement.HAVE_METADATA) {
        film.currentTime = time;
      } else {
        pendingSeek = time;
        film.load();
      }
    });
  }
  function setPoster() {
    film.poster = "sensing-feedback/overview/thermal-" + (narrow.matches ? "stacked" : "wide") + ".jpg";
  }
  setPoster();
  narrow.addEventListener("change", () => {
    pendingSeek = pendingSeek ?? film.currentTime;
    resumeOnLoad = !film.paused;
    setPoster();
    film.load();
  });
})();
