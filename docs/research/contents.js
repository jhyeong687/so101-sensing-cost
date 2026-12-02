"use strict";
(() => {
  const links = [...document.querySelectorAll(".contents-rail a")];
  const sections = links.map(a => document.getElementById(a.hash.slice(1)));
  let pending = false;
  function update() {
    const i = sections.findLastIndex(s => s.getBoundingClientRect().top <= 135);
    links.forEach((a,k) => {
      if(k === Math.max(0,i)) a.setAttribute("aria-current","true");
      else a.removeAttribute("aria-current");
    });
    pending = false;
  }
  window.addEventListener("scroll", () => { if(!pending){pending=true;requestAnimationFrame(update);} }, {passive:true});
  const menu = document.querySelector(".jump-mobile");
  menu.addEventListener("click", e => { if(e.target.closest("a")) menu.open = false; });
  update();
})();
