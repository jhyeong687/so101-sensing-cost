"use strict";
(() => {
  const audio = document.getElementById("recorded-sound");
  const time = document.getElementById("recorded-sim-time");
  const origin = Number(audio.dataset.start);
  const update = () => { time.textContent = (origin + audio.currentTime).toFixed(2) + " s"; };
  for (const type of ["loadedmetadata", "timeupdate", "seeked"]) audio.addEventListener(type, update);
  for (const button of document.querySelectorAll("[data-sound-time]")) {
    button.addEventListener("click", async () => {
      try {
        audio.currentTime = Number(button.dataset.soundTime) - origin;
        await audio.play();
      } catch { time.textContent = "아래 재생 버튼으로 들을 수 있습니다."; }
    });
  }
})();
