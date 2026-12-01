"use strict";

function setupTactilePanel(trace, rightToLeft) {
  const get = id => document.getElementById(id);
  const ns = "http://www.w3.org/2000/svg";
  function node(parent, tag, attrs={}) {
    const item=document.createElementNS(ns,tag);
    for(const [key,value] of Object.entries(attrs)) item.setAttribute(key,value);
    parent.append(item); return item;
  }
  const points=trace.taxel_xyz_mm;
  const center=[0,14.19,4.4];
  const panes=[get("pad-l"),get("pad-r")];
  const hue=trace.tactile_palette.map(color=>[1,3,5].map(start=>parseInt(color.slice(start,start+2),16)));
  const [low,high]=trace.tactile_Nscale;
  let mode="oblique", yaw=25, mounted=false, vectors=true, current, manual=null;
  const projected=[];
  const mmPerNewton=24;
  const previousForces=[[],[]];
  const padFrames=[], arrays=[], needles=[], rings=[], surface=[];
  // Connect neighboring measured positions to make the pad curvature legible in projection.
  const links=[];
  for(let i=0;i<points.length;i++) {
    for(let j=i+1;j<points.length;j++) {
      const dx=Math.abs(points[i][0]-points[j][0]),dy=Math.abs(points[i][1]-points[j][1]);
      const across=dx>2.8 && dx<3.4 && dy<1.8;
      const along=dx<.1 && dy>1.7 && dy<5.2 && !points.some((k,idx)=>idx!==i && idx!==j && Math.abs(k[0]-points[i][0])<.1 && (k[1]-points[i][1])*(k[1]-points[j][1])<0);
      if(across||along)links.push([i,j]);
    }
  }
  const names=["왼쪽","오른쪽"];
  const ids=["l","r"];
  function projection(x,y,z) {
    if(mode==="front") return [x,-y];
    const az=yaw*Math.PI/180,el=-17*Math.PI/180;
    const rotatedZ=-Math.sin(az)*x + Math.cos(az)*z;
    return [Math.cos(az)*x + Math.sin(az)*z, -(Math.cos(el)*y-Math.sin(el)*rotatedZ)];
  }
  function mountedProjection(side,x,y,z) {
    if(side===0 || !mounted)return projection(x,y,z);
    return projection(...rightToLeft.map(row=>row[0]*x+row[1]*y+row[2]*z));
  }
  function hueAt(t) {
    const k=t*(hue.length-1), index=Math.floor(k), a=hue[index], b=hue[Math.min(index+1,hue.length-1)];
    return "rgb("+a.map((n,c)=>Math.round(n+(b[c]-n)*(k-index))).join(",")+")";
  }
  // Outline the support of the measured point cloud; it is separate from the force encoding.
  function hull(coords) {
    const sorted=[...coords].sort((a,b)=>a[0]-b[0]||a[1]-b[1]);
    const half=list=>{
      const stack=[];
      for(const p of list) {
        while(stack.length>1) {
          const a=stack[stack.length-2], b=stack[stack.length-1];
          if((b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])>0) break;
          stack.pop();
        }
        stack.push(p);
      }
      stack.pop(); return stack;
    };
    return [...half(sorted),...half(sorted.reverse())];
  }
  for (const [side,pane] of panes.entries()) {
    pane.setAttribute("viewBox","-26 -24 52 48");
    const defs=node(pane,"defs");
    const grad=node(defs,"linearGradient",{id:"shell-"+side,x2:".85",y2:"1"});
    [["0%","#303a35"],["40%","#1e2622"],["100%","#171e1a"]].forEach(([offset,color])=>node(grad,"stop",{offset,"stop-color":color}));
    const shell=node(pane,"g",{"aria-hidden":"true",class:"pad-shell"});
    const rim=node(shell,"path",{fill:"#18201b",stroke:"#647859","stroke-width":3.4,"stroke-linejoin":"round"});
    const inner=node(shell,"path",{fill:"url(#shell-"+side+")",stroke:"#151c17","stroke-width":2.6,"stroke-linejoin":"round"});
    padFrames[side]=[rim,inner];
    surface[side]=node(shell,"path",{fill:"none",stroke:"#445249","stroke-width":.085,"stroke-opacity":.7});
    arrays[side]=points.map((pt,i)=>{
      const dot=node(pane,"circle",{class:"taxel",r:.5,"data-taxel":i+1});
      const title=node(dot,"title"); return {dot,title};
    });
    const arrows=node(pane,"g",{fill:"none",stroke:side?"#80dce9":"#b7f16a","stroke-width":.45,"stroke-linecap":"round","stroke-linejoin":"round","pointer-events":"none"});
    needles[side]=points.map(()=>node(arrows,"path",{"data-force-arrow":""}));
    rings[side]=node(pane,"path",{fill:"none",stroke:"#ddeabf","stroke-width":.21,"stroke-dasharray":".45 .35","pointer-events":"none"});
    function nearest(event) {
      if(!current || !pane.getScreenCTM()) return;
      const pos=new DOMPoint(event.clientX,event.clientY).matrixTransform(pane.getScreenCTM().inverse());
      let best=-1, distance=2.25**2;
      projected[side].forEach(([x,y],i)=>{const d=(x-pos.x)**2+(y-pos.y)**2; if(d<distance){distance=d;best=i;}});
      if(best>=0) {manual={side,i:best};render(current);}
    }
    pane.addEventListener("pointermove",event=>{ if(event.pointerType!=="touch") nearest(event); });
    pane.addEventListener("click",nearest);
    pane.addEventListener("keydown",event=>{
      const direction={ArrowRight:1,ArrowUp:1,ArrowLeft:-1,ArrowDown:-1}[event.key];
      if(!direction || !current) return;
      event.preventDefault();
      const previous=manual?.side===side ? manual.i : 0;
      manual={side,i:(previous+direction+points.length)%points.length};render(current);
    });
  }
  function placePoints() {
    previousForces.forEach(pad=>pad.length=0);
    for (const [s,sensors] of arrays.entries()){
      const xy=points.map(p=>mountedProjection(s,...p.map((v,i)=>v-center[i])));
      projected[s]=xy;
      const shape="M"+hull(xy).map(p=>p.map(n=>n.toFixed(3)).join(" ")).join("L")+"Z";
      for(const path of padFrames[s]) path.setAttribute("d",shape);
      surface[s].setAttribute("d",links.map(([a,b])=>"M"+xy[a].join(" ")+"L"+xy[b].join(" ")).join(""));
      sensors.forEach(({dot},i)=>{dot.setAttribute("cx",xy[i][0]);dot.setAttribute("cy",xy[i][1]);});
    }
  }
  const grad=get("pad-gradient");
  grad.style.background="linear-gradient(90deg,"+trace.tactile_palette.join(",")+")";
  get("pad-ends").textContent=low+"–"+high+" N/점";
  function vectorPath(side,i,force) {
    const [x,y]=projected[side][i];
    // Positive measured Z means compression into the pad, opposite its geometric +Z.
    const [dx,dy]=mountedProjection(side,mmPerNewton*force[0],mmPerNewton*force[1],-mmPerNewton*force[2]);
    const len=Math.hypot(dx,dy);
    if(!len)return "";
    const ex=x+dx, ey=y+dy, head=Math.min(1.55,len*.45),ux=dx/len,uy=dy/len;
    return "M"+x+" "+y+"L"+ex+" "+ey+"m"+(-head*ux-.46*head*uy)+" "+(-head*uy+.46*head*ux)+"L"+ex+" "+ey+"l"+(-head*ux+.46*head*uy)+" "+(-head*uy-.46*head*ux);
  }
  const signed=n=>(n>0?"+":"")+n.toFixed(3);
  function render(frame) {
    current=frame; get("pad-t").textContent=frame.t.toFixed(2)+" s";
    let strongest=0, peakSelection=null;
    for(const [side,values] of frame.taxels_N.entries()) {
      let peak=0,peakIndex=-1;
      values.forEach((v,i)=>{
        if(v>peak){peak=v;peakIndex=i;}
        const f=frame.taxels_xyz_N[side][i], old=previousForces[side][i];
        if(old && old[0]===f[0] && old[1]===f[1] && old[2]===f[2])return;
        previousForces[side][i]=f;
        const t=Math.max(0,Math.min(1,(v-low)/(high-low)));
        const {dot,title}=arrays[side][i];
        dot.setAttribute("r",(.48+.73*Math.sqrt(t)).toFixed(3));
        dot.setAttribute("fill",hueAt(t));
        dot.setAttribute("stroke",t>0?"#8ca66e":"#4d5a50");
        dot.setAttribute("stroke-width",t>0?.12:.09);
        dot.dataset.load=v.toFixed(5);
        title.textContent="#"+(i+1)+" · Fx "+signed(f[0])+" / Fy "+signed(f[1])+" / Fz "+signed(f[2])+" N";
        const arrow=needles[side][i]; arrow.setAttribute("d", vectors ? vectorPath(side,i,f) : "");
      });
      if(peak>strongest){strongest=peak;peakSelection={side,i:peakIndex};}
      get("force-"+ids[side]).textContent=frame.normal_N[side].toFixed(2)+" N";
      get("peak-"+ids[side]).textContent=peak>0?"#"+(peakIndex+1)+" · "+peak.toFixed(2)+" N":"0.00 N";
      rings[side].setAttribute("d","");
    }
    const selected=manual||peakSelection;
    if(selected){
      const {side,i}=selected, [x,y]=projected[side][i], radius=1.55;
      rings[side].setAttribute("d","M"+(x-radius)+" "+y+"a"+radius+" "+radius+" 0 1 1 "+(2*radius)+" 0a"+radius+" "+radius+" 0 1 1 "+(-2*radius)+" 0");
      get("pad-inspect-label").textContent=names[side]+" #"+(i+1)+(manual?" · 선택점":" · 최대 점");
      get("pad-pos").textContent="XYZ "+points[i].map(v=>v.toFixed(1)).join(" / ")+" mm";
      ["x","y","z"].forEach((axis,c)=>get("pad-f"+axis).textContent=signed(frame.taxels_xyz_N[side][i][c]));
    }else{
      get("pad-inspect-label").textContent="측정점 조회";
      get("pad-pos").textContent="패드를 탭하거나 방향키로 점을 고르세요.";
      ["x","y","z"].forEach(axis=>get("pad-f"+axis).textContent="—");
    }
    get("pad-note").textContent=vectors
      ? (mode==="front"?"화살표는 패드 XY면의 전단력입니다.":"화살표는 현재 시점에서 본 점별 3축 힘의 투영입니다.")+" 길이 "+mmPerNewton+" mm/N, Fz는 압축이 양수입니다."
      :"점의 크기와 초록색 농도는 법선 압축력, 상단 숫자는 패드 전체의 법선 압축력입니다.";
  }
  for(const button of document.querySelectorAll("[data-pad-mode]")) button.addEventListener("click",()=>{
    mode=button.dataset.padMode; get("rotate-pad").hidden=mode!=="oblique";
    document.querySelectorAll("[data-pad-mode]").forEach(b=>b.setAttribute("aria-pressed",String(b===button)));
    placePoints(); if(current)render(current);
  });
  get("pad-orientation").addEventListener("change",event=>{
    mounted=event.target.value==="mounted";placePoints();if(current)render(current);
  });
  get("yaw").addEventListener("input",event=>{yaw=Number(event.target.value);get("yaw-angle").textContent=yaw+"°";placePoints();if(current)render(current);});
  get("vectors").addEventListener("click",()=>{previousForces.forEach(pad=>pad.length=0);vectors=!vectors;get("vectors").setAttribute("aria-pressed",String(vectors));if(current)render(current);});
  placePoints();return render;
}
