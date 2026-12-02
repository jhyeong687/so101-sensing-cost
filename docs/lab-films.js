"use strict";
(() => {
  const films = [...document.querySelectorAll("[data-scroll-film]")];
  const motion = matchMedia("(prefers-reduced-motion: reduce)");
  const pausedByViewer = new WeakSet();
  let selected = null;
  let queued = false;

  // Choose one readable frame when two short films share a phone screen.
  function selectVisible() {
    queued = false;
    let next = null;
    let closest = Infinity;
    if (!document.hidden) {
      for (const film of films) {
        const {top, bottom, height} = film.getBoundingClientRect();
        const shown = Math.min(bottom, innerHeight) - Math.max(top, 0);
        if (height <= 0 || shown < Math.min(height, innerHeight) * 0.48) continue;
        const distance = Math.abs((top + bottom - innerHeight) / 2);
        if (distance < closest) {
          closest = distance;
          next = film;
        }
      }
    }
    if (selected === next) return;
    const previous = selected;
    selected = next;
    previous?.pause();
    if (next && !motion.matches && !pausedByViewer.has(next)) {
      next.play().catch(() => {}); // Native controls remain available if autoplay is blocked.
    }
  }

  function schedule() {
    if (queued) return;
    queued = true;
    requestAnimationFrame(selectVisible);
  }

  for (const film of films) {
    film.addEventListener("play", () => {
      if (film.paused) return;
      const previous = selected;
      selected = film;
      if (previous !== film) previous?.pause();
      pausedByViewer.delete(film);
    });
    film.addEventListener("pause", () => {
      if (selected === film && film.paused && !film.ended && !document.hidden) pausedByViewer.add(film);
    });
  }
  addEventListener("scroll", schedule, {passive: true});
  addEventListener("resize", schedule);
  document.addEventListener("visibilitychange", selectVisible);
  motion.addEventListener("change", () => {
    if (motion.matches) selected?.pause();
  });
  schedule();

  // Old bookmarks may specify a lab recording without a section.
  if (!location.hash) {
    const params = new URLSearchParams(location.search);
    if (params.has("material")) location.replace("#materials");
    else if (params.has("demo")) location.replace("#demos");
  }
})();
