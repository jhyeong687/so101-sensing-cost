"use strict";

// Only samples present in the archived model request can light up a channel.
function createSensorBoard(container, dialog, names, pause) {
  const channels=["rgb_left","rgb_right","wrist_rgb","depth","thermal","audio","touch_left","touch_right"];
  const statusNames={latest:"새 입력",history:"이력",repeated:"재전송",off:"미전달"};
  const slots=new Map();
  const reducedMotion=matchMedia("(prefers-reduced-motion: reduce)");
  const content=dialog.querySelector(".sample-detail");
  const ns="http://www.w3.org/2000/svg";


  function padSvg(name) {
    const svg=document.createElementNS(ns,"svg");
    svg.setAttribute("viewBox","-123 -117 231 303");
    svg.setAttribute("role","img");
    svg.setAttribute("aria-label",name+"의 측정점과 힘 방향");
    return svg;
  }

  function inspect(slot) {
    const sample=slot.sample;
    if(!sample)return;
    pause();
    content.replaceChildren();
    dialog.querySelector("h2").textContent=names[sample.channel];
    const caption=dialog.querySelector(".sample-caption");
    caption.textContent=statusNames[sample.origin]+" · 측정 "+sample.stamp.toFixed(2)+" s";
    if(slot.pad){
      content.append(slot.pad.cloneNode(true));
      const info=document.createElement("p");
      info.textContent=slot.load.textContent+" · 접촉 "+sample.points.length+"/77점 · 화살표 30 mm/N";
      content.append(info);
      if(sample.points.length){
        const table=document.createElement("table");
        const header=table.createTHead().insertRow();
        for(const label of ["원본 점 번호","Fx (N)","Fy (N)","Fz (N)"]){
          const th=document.createElement("th");th.scope="col";th.textContent=label;header.append(th);
        }
        const body=table.createTBody();
        for(const point of sample.points){
          const row=body.insertRow();
          point.forEach((value,i)=>row.insertCell().textContent=i?value.toFixed(4):value);
        }
        content.append(table);
      }
    }else{
      const image=slot.image.cloneNode();
      content.append(image);
      caption.append(" · "+slot.image.naturalWidth+" × "+slot.image.naturalHeight+" px");
    }
    dialog.showModal();
  }

  for(const channel of channels){
    const cell=document.createElement("button"),title=document.createElement("b"),frame=document.createElement("span");
    const foot=document.createElement("span"),status=document.createElement("span"),time=document.createElement("time");
    const isPad=channel.startsWith("touch_");
    title.textContent=names[channel];cell.type="button";cell.className="sensor-slot";cell.dataset.sensor=channel;
    cell.dataset.origin="off";cell.disabled=true;
    frame.className="sensor-frame";foot.className="sensor-meta";status.textContent=statusNames.off;
    const lamp=document.createElement("i");lamp.className="sensor-lamp";lamp.setAttribute("aria-hidden","true");
    foot.append(lamp,status,time);cell.append(title,frame,foot);container.append(cell);
    const slot={cell,title,frame,status,time,lamp};
    if(isPad){
      slot.pad=padSvg(names[channel]);slot.load=document.createElement("span");
      slot.load.className="sensor-load";frame.append(slot.pad,slot.load);cell.classList.add("touch-slot");
    }else{
      slot.image=document.createElement("img");slot.image.alt=names[channel];
      slot.image.hidden=true;frame.append(slot.image);
    }
    slots.set(channel,slot);
    cell.addEventListener("click",()=>inspect(slot));
  }

  function setSamples(samples) {
    for(const [channel,slot] of slots){
      const sample=samples.get(channel);
      if(!sample&&!slot.sample)continue;
      if(sample&&!reducedMotion.matches&&!slot.lamp.getAnimations().length){
        slot.lamp.animate([{boxShadow:"0 0 0 3px #c3eec598"},{boxShadow:"0 0 0 0 transparent"}],{duration:650,easing:"ease-out"});
      }
      slot.sample=sample;
      const origin=sample?.origin||"off", stamp=sample?sample.stamp.toFixed(2)+" s":"";
      slot.cell.dataset.origin=origin;slot.cell.disabled=!sample;
      slot.status.textContent=statusNames[origin];slot.time.textContent=stamp;
      slot.title.textContent=names[sample?.channel||channel];
      slot.cell.setAttribute("aria-label",[slot.title.textContent,statusNames[origin],stamp,sample?"확대":""].filter(Boolean).join(" · "));
      if(slot.image){
        if(sample&&slot.image.dataset.digest!==sample.digest){
          slot.image.src="data:image/png;base64,"+sample.image;
          slot.image.dataset.digest=sample.digest;
        }
        slot.image.hidden=!sample;
      }else if(slot.draw){
        // Archived prompt indices start at zero. The vector renderer uses pad numbers 1–77.
        const vectors=(sample?.points||[]).map(([index,...xyz])=>[index+1,...xyz]);
        const [total]=forceTotals([vectors]);
        slot.draw(vectors,total,false);
        slot.load.textContent=sample?(vectors.length?total[2].toFixed(2)+" N":"접촉 없음"):"";
      }
    }
  }

  function setGeometry(points) {
    for(const [channel,slot] of slots){
      if(!slot.pad)continue;
      slot.pad.replaceChildren();
      slot.draw=makeForcePad(slot.pad,points,30,Number(channel==="touch_right"),null,25,true);
    }
  }
  return {setSamples,setGeometry};
}

function samplesFromPacket(pack, event, images) {
  const repeated=event.repeated_sample_times_s||{}, latest=event.new_sample_times_s||{};
  const samples=new Map();
  for(const [channel,digest,stamp,source] of pack.images){
    const key=channel==="thermal-crop"?"thermal":channel;
    const origin=source==="history"?"history":repeated[key]===stamp?"repeated":"latest";
    samples.set(key,{channel,digest,stamp,origin,image:images[digest]});
  }
  for(const [channel,readings] of Object.entries(pack.pads)){
    for(const [time,points] of Object.entries(readings)){
      const stamp=Number(time);
      const origin=latest[channel]===stamp?"latest":repeated[channel]===stamp?"repeated":"history";
      samples.set(channel,{channel,stamp,origin,points});
    }
  }
  return samples;
}
