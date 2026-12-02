"use strict";

// Orthographic view of one pad's own frame. Positive measured Fz points into its skin.
function makeForcePad(svg, coordinates, mmPerNewton, side, rightToLeft, azimuthDeg, standalone=false) {
  const ns = "http://www.w3.org/2000/svg";
  function element(parent, tag, props) {
    const el = document.createElementNS(ns, tag);
    for (const [key, val] of Object.entries(props)) el.setAttribute(key,val);
    parent.append(el);
    return el;
  }
  const az = azimuthDeg*Math.PI/180, el = -19*Math.PI/180, scale = 6.6;
  function project(x,y,z) {
    return [scale*(Math.cos(az)*x+Math.sin(az)*z),
            -scale*(Math.cos(el)*y-Math.sin(el)*(-Math.sin(az)*x+Math.cos(az)*z))];
  }
  const color=side ? "#7bd7e4" : "#b9ef70";
  const view=(x,y,z)=>side===0 || !rightToLeft?project(x,y,z):project(...rightToLeft.map(row=>row[0]*x+row[1]*y+row[2]*z));
  const points=coordinates.map(([x,y,z])=>view(x,y-14.19,z-4.4));
  const group = element(svg,"g",{transform:standalone ? "translate(0 0)" : "translate("+(side?429:170)+" 156)"});
  // Cross-links join actual neighboring taxels on the curved support.
  points.forEach(([x,y],i)=>{
    for(let j=i+1;j<points.length;j++){
      const dx=Math.abs(coordinates[i][0]-coordinates[j][0]);
      const dy=Math.abs(coordinates[i][1]-coordinates[j][1]);
      if(dx>2.8 && dx<3.4 && dy<1.8)
        element(group,"line",{x1:x,y1:y,x2:points[j][0],y2:points[j][1],stroke:"#293b32","stroke-width":1});
    }
  });
  const rows = new Map();
  coordinates.forEach(([x,y],i) => {
    const key = x.toFixed(2);
    if (!rows.has(key)) rows.set(key,[]);
    rows.get(key).push({i,y});
  });
  for (const column of rows.values()) {
    column.sort((a,b)=>a.y-b.y);
    element(group,"polyline",{points:column.map(({i})=>points[i].join(",")).join(" "),
            fill:"none",stroke:"#324640","stroke-width":1});
  }
  for (const [x,y] of points) element(group,"circle",{cx:x,cy:y,r:2.5,fill:"#719187"});
  const arrows = element(group,"g",{"data-pad":side});
  const slots = new Map();
  const sideText = !standalone && element(svg,"text",{x:side?452:153,y:22,fill:color,"text-anchor":"middle","font-size":17,"font-weight":650});
  if(sideText) sideText.textContent = side?"오른쪽 패드":"왼쪽 패드";
  const loadText = !standalone && element(svg,"text",{x:side?452:153,y:294,fill:color,"text-anchor":"middle","font-size":16});
  return function drawPad(vectors,total,contactMode) {
    const active = new Set();
    for (let j=0;j<vectors.length;j++) {
      const row=vectors[j];
      const index=contactMode?"contact-"+j:row[0];
      const [x,y]=contactMode?view(row[0],row[1]-14.19,row[2]-4.4):points[index-1];
      const [fx,fy,fz]=row.slice(-3);
      active.add(index);
      let mark = slots.get(index);
      if (!mark) {
        const glyph=element(arrows,"g",{"data-taxel":index,transform:"translate("+x+" "+y+")"});
        const path=element(glyph,"path",{fill:color,stroke:color,"stroke-linejoin":"round","stroke-width":2.3});
        element(glyph,"circle",{cx:0,cy:0,r:standalone?4.8:3.3,fill:standalone?color:"#0b1210",stroke:"#f7fff6","stroke-width":1.65});
        mark={glyph,path};slots.set(index,mark);
      }
      mark.glyph.setAttribute("transform","translate("+x+" "+y+")");
      const gain=contactMode?mmPerNewton/2:mmPerNewton;
      const [dx,dy] = view(fx*gain,fy*gain,-fz*gain);
      const len=Math.hypot(dx,dy);
      mark.glyph.removeAttribute("display");
      if (!len) { mark.path.removeAttribute("d"); continue; }
      const ux=dx/len,uy=dy/len,head=Math.min(10,len*.44),wing=head*.46;
      const x1=dx-ux*head,y1=dy-uy*head;
      mark.path.setAttribute("d",`M0 0L${dx} ${dy}M${dx} ${dy}L${x1-uy*wing} ${y1+ux*wing}L${x1+uy*wing} ${y1-ux*wing}Z`);
    }
    for (const [index,{glyph}] of slots) if (!active.has(index)) glyph.setAttribute("display","none");
    arrows.dataset.active=active.size;
    if(loadText) loadText.textContent=active.size ? "Fz  "+total[2].toFixed(2)+" N" : "접촉 없음 · 0 N";
  };
}

function makeForceField(svg, coordinates, mmPerNewton, rightToLeft=null, azimuthDeg=46) {
  const drawPads=[0,1].map(side=>makeForcePad(svg,coordinates,mmPerNewton,side,rightToLeft,azimuthDeg));
  return (pads,totals,contactMode=false)=>drawPads.forEach((draw,i)=>draw(pads[i],totals[i],contactMode));
}

function forceTotals(pads) {
  return pads.map(points=>points.reduce((sum,[,fx,fy,fz])=>[sum[0]+fx,sum[1]+fy,sum[2]+fz],[0,0,0]));
}

// Draw the recorded profile once. Only cursor positions and readouts change during playback.
function drawForceHistory(plots, totals, start, end, selection) {
  const axes=selection==="all"?[0,1,2]:[Number(selection)];
  const values=totals.flatMap(pair=>pair.flatMap(v=>axes.map(k=>v[k])));
  const minimum=Math.min(0, Math.min(...values)), maximum=Math.max(0, Math.max(...values));
  const target=Math.max((maximum-minimum)/3,0.05);
  const magnitude=10**Math.floor(Math.log10(target));
  const step=[1,2,5,10].find(n=>n*magnitude>=target)*magnitude;
  const lo=Math.floor(minimum/step)*step, hi=Math.max(lo+step,Math.ceil(maximum/step)*step);
  const x=f=>44+444*f, y=v=>112-98*(v-lo)/(hi-lo);
  const axisColors=["#81bed0","#e1b477","#b3ee66"], padColors=["#b9ef70","#7bd7e4"];
  const svgNS="http://www.w3.org/2000/svg";
  const draw=(parent,tag,attrs)=>{
    const e=document.createElementNS(svgNS,tag);
    for(const [key,val] of Object.entries(attrs))e.setAttribute(key,val);
    parent.append(e);
    return e;
  };
  const fixed=n=>n.toFixed(2);
  const cursors=plots.map((plot,side)=>{
    plot.replaceChildren();
    for(let i=0;i<=Math.round((hi-lo)/step);i++){
      const value=lo+i*step, h=y(value);
      draw(plot,"line",{x1:x(0),x2:x(1),y1:h,y2:h,stroke:Math.abs(value)<1e-9?"#657267":"#2f3a35"});
      draw(plot,"text",{x:34,y:h+4,"text-anchor":"end"}).textContent=String(Number(value.toFixed(3)));
    }
    draw(plot,"text",{x:6,y:16}).textContent="N";
    for(const f of [0,.5,1]){
      const tx=x(f);
      draw(plot,"line",{x1:tx,x2:tx,y1:14,y2:115,stroke:"#2f3a35","stroke-dasharray":"2 4"});
      draw(plot,"text",{x:tx,y:135,"text-anchor":f===0?"start":f===1?"end":"middle"}).textContent=fixed(start+f*(end-start))+" s";
    }
    const dots=axes.map(axis=>{
      const color=axes.length===1?padColors[side]:axisColors[axis];
      const path=totals.map((f,i)=>(i?"L":"M")+fixed(x(i/Math.max(1,totals.length-1)))+" "+fixed(y(f[side][axis]))).join(" ");
      if(axes.length===1 && axis===2){
        draw(plot,"path",{d:path+"L"+x(1)+" "+y(0)+"H"+x(0)+"Z",fill:color,opacity:.08});
      }
      draw(plot,"path",{d:path,fill:"none",stroke:color,"stroke-width":2,"vector-effect":"non-scaling-stroke"});
      return draw(plot,"circle",{r:3.8,stroke:"#121b17",fill:color,"stroke-width":1.5});
    });
    const line=draw(plot,"line",{y1:12,y2:116,stroke:"#c9d6cd","stroke-dasharray":"3 3"});
    // Move dots above all traces and the vertical guide.
    dots.forEach(dot=>plot.append(dot));
    return {dots,line};
  });
  return index=>{
    const xx=x(index/Math.max(1,totals.length-1));
    cursors.forEach(({dots,line},side)=>{
      line.setAttribute("x1",xx);line.setAttribute("x2",xx);
      dots.forEach((dot,j)=>{
        dot.setAttribute("cx",xx);dot.setAttribute("cy",y(totals[index][side][axes[j]]));
      });
    });
  };
}
