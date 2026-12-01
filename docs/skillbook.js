"use strict";

function setupSkillbookUI(selectCamera, stopSound) {
  const el = id => document.getElementById(id);
  const workspace=el("console");
  const roster=[...document.querySelectorAll("button[data-skill]")];
  const modes=[...document.querySelectorAll("button[data-workspace]")];
  const catalog={
    sense_heat:{kind:"thermal",detail:"32×24 겉보기 온도 배열을 읽습니다. 가까운 표면이 뒤의 통을 가릴 수 있습니다."},
    feel_contact:{kind:"tactile",detail:"양쪽 손가락의 77점씩을 함께 읽습니다. 한쪽에 먼저 힘이 걸리는지, 파지한 뒤 접촉이 유지되는지 살핍니다."},
    listen:{kind:"audio",detail:"이 시점의 마이크 신호에서 접촉과 모터 소리를 살핍니다. 파형과 주파수 분포를 바꿔 볼 수 있습니다."},
    look_left:{kind:"camera",view:"rgb_left",detail:"로봇 왼쪽 고정 카메라에서 통과 트레이가 어떻게 보이는지 확인합니다."},
    look_right:{kind:"camera",view:"rgb_right",detail:"로봇 오른쪽 고정 카메라에서 반대편의 표면과 접근 여유를 확인합니다."},
    look_wrist:{kind:"camera",view:"wrist_rgb",detail:"그리퍼에 붙은 RGB 카메라에서 손끝과 통 주변을 확인합니다."},
    measure_depth:{kind:"camera",view:"depth",detail:"손목 카메라의 광축 방향 거리를 읽습니다. 유효 범위 밖인 픽셀은 거리를 제공하지 않습니다."},
    move:{kind:"action",detail:"엔드이펙터의 다음 목표를 지정합니다.",label:"엔드이펙터 목표 → 로컬 IK",effect:"로컬 실행기는 목표의 도달 가능성과 관절 한계를 확인하고 시뮬레이션을 진행합니다. 다음 판단에서는 실행 피드백을 받습니다."},
    set_grip:{kind:"action",detail:"두 턱 사이의 간격을 지정합니다.",label:"목표 턱 간격 → 그리퍼",effect:"로컬 실행기가 양쪽 턱을 움직입니다. 손끝의 힘이 궁금하다면 그다음 판단에서 양쪽 손끝 느끼기를 고를 수 있습니다."},
    finish:{kind:"action",detail:"작업을 끝냈다고 판단한 시점에 선택합니다.",label:"완료 선언 → 독립 평가기",effect:"평가기에서 따뜻한 통의 식별과 배치, 기립 안정성 및 그리퍼 분리 상태를 확인하고 에피소드를 종료합니다."},
    give_up:{kind:"action",detail:"작업을 계속할 수 없다고 판단한 시점에 선택합니다.",label:"포기 선언 → 실패 종료",effect:"해당 에피소드를 실패로 집계합니다. 첫 지시부터 포기까지 발생한 호출 비용도 분석에 포함합니다."}
  };
  const panes={camera:document.querySelector(".camera-card"),thermal:document.querySelector(".thermo-card"),tactile:document.querySelector(".tactile-card"),audio:document.querySelector(".audio-card")};
  let skill="feel_contact";
  let mode=["#skillbook","#tactile"].includes(location.hash)?"book":"all";
  function update() {
    const entry=catalog[skill],book=mode==="book";
    workspace.dataset.workspace=mode;workspace.dataset.kind=entry.kind;
    document.getElementById("observatory").dataset.workspace=mode;
    for(const button of modes)button.setAttribute("aria-pressed",String(button.dataset.workspace===mode));
    for(const button of roster)button.setAttribute("aria-pressed",String(button.dataset.skill===skill));
    for(const [kind,pane] of Object.entries(panes))pane.hidden=book && kind!==entry.kind;
    const action=el("action-output");action.hidden=!book||entry.kind!=="action";
    if(!action.hidden){el("action-label").textContent=entry.label;el("action-effect").textContent=entry.effect;}
    el("selected-id").textContent=skill;
    const currentButton=roster.find(b=>b.dataset.skill===skill);
    el("skill-title").textContent=currentButton.querySelector("b").textContent;
    el("skill-desc").textContent=entry.detail;
    if(book && entry.view)selectCamera(entry.view);
    if(!book)selectCamera("thermal_rgb");
    if(book && entry.kind!=="audio")stopSound();
    el("listen").hidden=book && entry.kind!=="audio";
  }
  roster.forEach(button=>button.addEventListener("click",()=>{skill=button.dataset.skill;update();}));
  modes.forEach(button=>button.addEventListener("click",()=>{mode=button.dataset.workspace;update();}));
  window.addEventListener("hashchange",()=>{
    if(location.hash==="#tactile"){skill="feel_contact";mode="book";update();}
    else if(["#all-sensors","#observatory"].includes(location.hash)){mode="all";update();}
    else if(location.hash==="#skillbook"){mode="book";update();}
  });
  update();
}

function setupWarmComparison() {
  const buttons=[...document.querySelectorAll("[data-warm]")];
  const camera=document.getElementById("warm-camera"), thermal=document.getElementById("warm-thermal");
  const selector=document.getElementById("warm-rgb");
  let condition="labelled", metadata;
  function show() {
    const side=selector.value,label=side==="right"?"오른쪽":"왼쪽";
    camera.src="media/warm/"+condition+"-"+side+".jpg";
    camera.alt=(condition==="labelled"?"온도 색 표시를 사용한":"온도 색 표시가 없는")+" 초기 장면의 "+label+" RGB 관측";
    thermal.src="media/warm/"+condition+"-thermal.png";
    document.getElementById("warm-cam-text").textContent=label;
    if(metadata){
      const range=metadata.conditions[condition].thermal_range_C;
      document.getElementById("warm-sample").textContent="관측 픽셀 범위 "+range[0].toFixed(1)+"–"+range[1].toFixed(1)+" °C · 두 표시 조건의 열화상 배열이 같습니다.";
    }
    document.getElementById("warm-explain").textContent=condition==="labelled"?"온도 반응 패치가 주황색과 회색으로 보이면 RGB로 온도 단서를 얻을 수 있습니다.":"두 표면은 같은 회색입니다. 열화상에서는 표면별 겉보기 온도의 차이를 볼 수 있습니다.";
    for(const button of buttons)button.setAttribute("aria-pressed",String(button.dataset.warm===condition));
  }
  buttons.forEach(button=>button.addEventListener("click",()=>{condition=button.dataset.warm;show();}));
  selector.addEventListener("change",show);
  fetch("media/warm/pair.json").then(r=>r.ok?r.json():null).then(data=>{if(data){metadata=data;show();}}).catch(()=>{});
  thermal.addEventListener("pointermove",event=>{
    if(!metadata?.thermal_C)return;
    const rect=thermal.getBoundingClientRect(), scale=Math.min(rect.width/32,rect.height/24);
    const x=Math.floor((event.clientX-rect.left-(rect.width-scale*32)/2)/scale);
    const y=Math.floor((event.clientY-rect.top-(rect.height-scale*24)/2)/scale);
    thermal.title=x>=0&&x<32&&y>=0&&y<24 ? "픽셀 ("+x+", "+y+") · "+metadata.thermal_C[y][x].toFixed(1)+" °C" : "";
  });
}
setupWarmComparison();
