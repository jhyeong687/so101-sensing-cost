"use strict";
(() => {
  const host = document.getElementById("outcome-chart");
  const table = document.getElementById("condition-totals");
  const rows = [...table.tBodies[0].rows];
  const metrics = [
    {label: "성공당 비용", col: 4, step: .25, unit: "USD",
      note: "실패한 실행까지 포함한 총 환산액을 성공 횟수로 나눴다. 구독에 기록된 토큰에 당시 API 단가를 적용했다."},
    {label: "모델 호출", col: 2, step: 75, unit: "회",
      note: "16개 장면에서 모델이 다음 동작이나 관측을 결정한 횟수다. 별도 요청에서 동작 직후 요청으로 바꾸자 78회 줄었다."},
    {label: "별도 센서 요청", col: 3, step: 35, unit: "회",
      note: "관측만 요청한 호출을 셌다. E에서 움직임에 붙인 센서 요청은 이 수에 포함하지 않는다."}
  ];
  function el(tag, name, text) {
    const node = document.createElement(tag);
    if (name) node.className = name;
    if (text) node.textContent = text;
    return node;
  }
  const figure = el("figure", "outcome-figure");
  const head = el("div", "outcome-head");
  const title = el("h3", "", "세 관측 방식의 결과");
  const choices = el("div", "outcome-choices");
  choices.setAttribute("role", "group");
  choices.setAttribute("aria-label", "그래프에 표시할 지표");
  head.append(title, choices);
  const plot = el("div", "outcome-plot");
  const caption = el("figcaption");
  caption.setAttribute("aria-live", "polite");
  figure.append(head, plot, caption);
  const series = rows.map(row => {
    const bar = el("div", "outcome-row");
    const name = el("span", "outcome-name", row.cells[0].textContent);
    const track = el("div", "outcome-track");
    const fill = el("i");
    track.setAttribute("aria-hidden", "true");
    track.append(fill);
    const value = el("b");
    bar.append(name, track, value);
    plot.append(bar);
    return {row, fill, value};
  });
  const axis = el("div", "outcome-axis");
  axis.setAttribute("aria-hidden", "true");
  const origin = el("span", "", "0");
  const end = el("span");
  axis.append(origin, end);
  plot.append(axis);
  function show(metric) {
    const labels = rows.map(row => row.cells[metric.col].textContent.trim());
    const values = labels.map(label => Number(label.replace(/[$,]/g, "")));
    const scale = Math.max(metric.step, Math.ceil(Math.max(...values) / metric.step) * metric.step);
    series.forEach(({fill, value}, i) => {
      fill.style.transform = "scaleX(" + values[i] / scale + ")";
      value.textContent = labels[i] + (metric.unit === "회" ? "회" : "");
    });
    end.textContent = scale + " " + metric.unit;
    caption.textContent = metric.note;
    [...choices.children].forEach((button, i) => {
      button.setAttribute("aria-pressed", String(metric === metrics[i]));
    });
  }
  for (const metric of metrics) {
    const button = el("button", "", metric.label);
    button.type = "button";
    button.addEventListener("click", () => show(metric));
    choices.append(button);
  }
  show(metrics[0]);
  host.replaceChildren(figure);
})();

// Keep the short comparison at the top tied to the published table.
(() => {
  const plot = document.getElementById("brief-bars");
  const labels = ["A 전체 전달", "C 별도 요청", "E 동작 직후"];
  [...document.querySelectorAll("#condition-totals tbody tr")].forEach((row, i) => {
    const name = document.createElement("span");
    const bar = document.createElement("i");
    const price = document.createElement("strong");
    name.textContent = labels[i];
    price.textContent = row.cells[4].textContent;
    bar.style.setProperty("--amount", Number(price.textContent.slice(1)));
    plot.append(name, bar, price);
  });
  const observer = new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting) return;
    plot.parentElement.parentElement.classList.add("in-view");
    observer.disconnect();
  });
  observer.observe(plot.parentElement.parentElement);
})();
