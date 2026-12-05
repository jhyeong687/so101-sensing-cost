const chapterMenu = document.getElementById("chapter-menu");
const smallScreen = matchMedia("(max-width: 900px)");
chapterMenu.open = !smallScreen.matches;
smallScreen.addEventListener("change", event => { chapterMenu.open = !event.matches; });

const sound = document.querySelector("#sound");
const wave = document.querySelector("#study-wave");
const clip = document.querySelector("#clip");
const playTime = document.querySelector("#audio-time");
const pen = wave.getContext("2d");
let frame;
function paint() {
  const w = wave.width;
  const h = wave.height;
  const peaks = audioExample.peaks[clip.value];
  pen.clearRect(0, 0, w, h);
  pen.fillStyle = "#80cbd1";
  peaks.forEach((peak, i) => {
    const height = Math.max(1, h * .86 * peak / audioExample.scale);
    pen.fillRect(i * w / peaks.length, (h - height) / 2, Math.ceil(w / peaks.length), height);
  });
  pen.strokeStyle = "#ffaf72";
  pen.lineWidth = Math.max(1, devicePixelRatio);
  pen.setLineDash([5, 5]);
  for (const t of audioExample.events) {
    const x = w * t / audioExample.duration;
    pen.beginPath(); pen.moveTo(x, 0); pen.lineTo(x, h); pen.stroke();
  }
  pen.setLineDash([]);
  pen.fillStyle = "white";
  pen.fillRect(Math.min(w - 2, w * sound.currentTime / audioExample.duration), 0, pen.lineWidth * 2, h);
  playTime.textContent = sound.currentTime.toFixed(2) + " / 3.50 s";
}
function animate() {
  paint();
  if (!sound.paused && !sound.ended) frame = requestAnimationFrame(animate);
}
new ResizeObserver(() => {
  wave.width = Math.max(1, Math.round(wave.clientWidth * devicePixelRatio));
  wave.height = Math.max(1, Math.round(wave.clientHeight * devicePixelRatio));
  paint();
}).observe(wave);
sound.addEventListener("playing", () => { cancelAnimationFrame(frame); animate(); });
for (const event of ["pause", "ended", "seeked", "loadedmetadata"]) sound.addEventListener(event, paint);
let switchIndex = 0;
clip.addEventListener("change", () => {
  const time = sound.currentTime;
  const playing = !sound.paused;
  const sequence = ++switchIndex;
  sound.pause();
  sound.src = "sensing-feedback/heldout-strong-" + clip.value + ".wav";
  sound.addEventListener("loadedmetadata", () => {
    if (sequence !== switchIndex) return;
    sound.currentTime = time;
    if (playing) sound.play().catch(() => {});
    paint();
  }, { once: true });
});
