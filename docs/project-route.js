"use strict";

(() => {
  const projectAnchors = new Set([
    "", "main", "astra-runs", "demo-title", "pilot", "project-player", "comparison",
    "results-title", "comparison-tables", "record", "record-title"
  ]);

  function openArchive() {
    const {hash, search, href} = location;
    const anchor = hash.slice(1);
    const params = new URLSearchParams(search);
    const section = params.has("call") ? "astra-runs" :
      (!anchor && params.has("material") ? "materials" : (!anchor && params.has("demo") ? "demos" : anchor));
    if (params.has("call") || !projectAnchors.has(section)) {
      const archive = new URL("archive.html", href);
      archive.search = search;
      archive.hash = section;
      location.replace(archive);
    }
  }
  openArchive();
  window.addEventListener("hashchange", openArchive);
})();
