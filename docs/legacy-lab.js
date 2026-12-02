"use strict";
(() => {
  const labAnchors=new Set([
    "observatory", "skillbook", "all-sensors", "console", "run-meta", "play", "seek", "time",
    "phase", "yield-jump", "jump", "listen", "load-error", "retry-console", "selected-id",
    "skill-title", "skill-desc", "camera-title", "view-id", "skill-camera", "aligned-camera",
    "depth-empty", "sensor-camera-select", "camera-note", "thermal-time", "thermal", "temp-lo",
    "temp-hi", "therm-range", "tactile", "pad-t", "vectors", "pad-peak-jump", "pad-orientation",
    "rotate-pad", "yaw", "yaw-angle", "force-l", "pad-l", "pad-help-l", "peak-l", "force-r",
    "pad-r", "pad-help-r", "peak-r", "pad-gradient", "pad-ends", "pad-inspect-label", "pad-pos",
    "pad-fx", "pad-fy", "pad-fz", "pad-note", "wave", "spectrum", "spectrum-note", "rms-time",
    "rms", "action-output", "action-label", "action-effect", "force-axis", "curve-legend",
    "force-time", "force-range", "shell-now", "shell-set", "ee", "valid", "demos", "demo-head",
    "task-command", "task-cases", "task-film", "task-result", "task-data", "task-now",
    "task-moments", "task-material", "native-title", "monitor-disclosure", "paired-monitor",
    "contact-comparison", "materials", "mat-title", "mat-trials", "mat-source", "mat-loading",
    "mat-body", "mat-camera-note", "mat-play", "mat-time", "mat-clock", "mat-sound",
    "mat-camera-title", "mat-camera-source", "mat-image-time", "mat-camera", "mat-aligned-rgb",
    "mat-rgb-roi", "mat-heat-time", "mat-heat", "mat-cup-roi", "mat-heat-empty", "mat-heat-note",
    "mat-temp", "mat-field-time", "mat-field", "mat-l", "mat-r", "mat-label-a", "mat-dent",
    "mat-label-b", "mat-residual", "mat-db", "mat-phase-row", "mat-phase", "mat-thermal-jumps",
    "mat-evidence", "mat-dip", "mat-read-strip", "mat-plastic", "mat-rise", "mat-heat-work",
    "mat-sectors", "mat-sector-list", "mat-force-plot", "mat-force-axis", "mat-task-plot-title",
    "mat-task-keys", "mat-dent-plot", "mat-na", "mat-dent-axis", "mat-rate", "mat-wave-plot",
    "mat-wave-axis", "mat-detail", "mat-raw-file", "mat-wave-file", "mat-data-file",
    "mat-decisions", "rig", "grid", "protocol", "warm-title", "warm-rgb", "warm-camera",
    "warm-cam-text", "warm-thermal", "warm-explain", "warm-sample"
  ]);
  function route(){
    const url=new URL(location.href);
    if(!labAnchors.has(url.hash.slice(1))&&!url.searchParams.has("demo")&&!url.searchParams.has("material"))return;
    const lab=new URL("lab.html",url);lab.search=url.search;lab.hash=url.hash;
    location.replace(lab);
  }
  route();
  addEventListener("hashchange",route);
})();
