"use strict";

(() => {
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
