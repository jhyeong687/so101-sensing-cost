const acousticChooser = document.getElementById("acoustic-case");
acousticChooser?.addEventListener("change", () => {
  const video = document.getElementById("acoustic-model-film");
  const directory = "sensing-feedback/acoustic-runs/" + acousticChooser.value + "/";
  for (const note of document.querySelectorAll("[data-acoustic-scene]")) {
    note.hidden = note.dataset.acousticScene !== acousticChooser.value;
  }
  video.poster = directory + "poster.webp";
  video.defaultPlaybackRate = video.playbackRate;
  video.src = directory + "replay.mp4";
  video.play().catch(() => {});
});
