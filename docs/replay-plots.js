"use strict";

function setupForceTimeline(frames, duration, interval) {
  const plot = document.getElementById("force-time");
  const el = (tag,attrs) => {
    const node = document.createElementNS("http://www.w3.org/2000/svg",tag);
    for(const [attr,value] of Object.entries(attrs)) node.setAttribute(attr,value);
    plot.append(node); return node;
  };
  const selector=document.getElementById("force-axis"),legend=document.getElementById("curve-legend");
  const cursor=el("line",{y1:0,y2:80,x1:0,x2:0,stroke:"#d6dfd4","stroke-width":1,"vector-effect":"non-scaling-stroke"});
  function paint() {
    plot.replaceChildren(); legend.replaceChildren();
    const side=selector.value==="left"?0:1;
    const series=selector.value==="both"
      ? ["왼쪽 법선력","오른쪽 법선력"].map((name,i)=>({name,color:["#b6ed59","#80bcc7"][i],values:frames.map(f=>f.normal_N[i])}))
      : ["Fx","Fy","Fz"].map((name,i)=>({name,color:["#79b8c9","#cda3e3","#b6ed59"][i],values:frames.map(f=>f.taxels_xyz_N[side].reduce((sum,xyz)=>sum+xyz[i],0))}));
    const values=series.flatMap(line=>line.values);
    const hi=Math.max(1,Math.ceil(Math.max(...values))),lo=Math.min(0,Math.floor(Math.min(...values)));
    const y=value=>76-72*(value-lo)/(hi-lo);
    [hi,lo,0].filter((v,i,arr)=>arr.indexOf(v)===i).forEach(v=>el("line",{x1:0,x2:640,y1:y(v),y2:y(v),stroke:v===0?"#627569":"#2d382f","vector-effect":"non-scaling-stroke"}));
    for(const line of series){
      const label=document.createElement("span"),mark=document.createElement("i");
      mark.style.background=line.color; label.append(mark,document.createTextNode(line.name));legend.append(label);
      const points=frames.map((f,i)=>[640*f.t/duration,y(line.values[i])].join(",")).join(" ");
      el("polyline",{points,fill:"none",stroke:line.color,"stroke-width":2,"stroke-linejoin":"round","vector-effect":"non-scaling-stroke"});
    }
    plot.append(cursor);
    document.getElementById("force-range").textContent=lo+"…"+hi+" N / 0–"+duration.toFixed(2)+" s · "+(1/interval).toFixed(0)+" Hz 표시 프레임";
  }
  selector.addEventListener("change",paint); paint();
  return (t) => {
    const x = Math.max(1, Math.min(639,640*t/duration));
    cursor.setAttribute("x1",x); cursor.setAttribute("x2",x);
  };
}

// Radix-2 FFT of real, windowed PCM. Amplitudes below use the Hann coherent gain.
function fftInPlace(real, imag) {
  const n = real.length;
  for(let i=1,j=0; i<n; i++){
    let bit=n/2;
    while (j & bit) { j ^= bit; bit >>= 1; }
    j ^= bit;
    if (i<j) [real[i],real[j]]=[real[j],real[i]];
  }
  for(let size=2;size<=n;size*=2) {
    const half=size/2, angle=-2*Math.PI/size, cr=Math.cos(angle), ci=Math.sin(angle);
    for(let begin=0;begin<n;begin+=size){
      let wr=1, wi=0;
      for(let j=begin;j<begin+half;j++){
        const k=j+half, tr=wr*real[k]-wi*imag[k],ti=wr*imag[k]+wi*real[k];
        real[k]=real[j]-tr; imag[k]=imag[j]-ti; real[j]+=tr; imag[j]+=ti;
        const next=wr*cr-wi*ci; wi=wr*ci+wi*cr; wr=next;
      }
    }
  }
}

async function renderSpectrogram(url, sampleRate, canvas) {
  const response = await fetch(url);
  if (!response.ok) throw new Error("audio response");
  const context = new OfflineAudioContext(1,1,sampleRate);
  const buffer = await context.decodeAudioData(await response.arrayBuffer());
  const signal = buffer.getChannelData(0);
  const bins=512, real=new Float64Array(bins), imag=new Float64Array(bins);
  const window = Float64Array.from({length:bins},(_,i)=>.5-.5*Math.cos(2*Math.PI*i/(bins-1)));
  const gain=2/window.reduce((sum,n)=>sum+n,0);
  const w=canvas.width, h=canvas.height;
  const binIndex = Array.from({length:h},(_,y)=>Math.round((16000*(187.5/16000)**(y/(h-1)))*bins/buffer.sampleRate));
  const plot=canvas.getContext("2d"), image=plot.createImageData(w,h);
  const colors=[[19,24,30],[40,48,83],[66,92,116],[90,145,131],[180,202,104],[249,226,126]];
  for(let x=0;x<w;x++){
    const center=Math.round(x*(signal.length-1)/(w-1));
    imag.fill(0);
    for(let i=0;i<bins;i++) real[i]=(signal[center-bins/2+i] || 0)*window[i];
    fftInPlace(real,imag);
    for(let y=0;y<h;y++){
      const k=binIndex[y];
      const db=20*Math.log10(Math.max(1e-8, Math.hypot(real[k],imag[k])*gain));
      const t=Math.max(0,Math.min(1,(db+90)/65))*(colors.length-1);
      const i=Math.floor(t),a=colors[i],b=colors[Math.min(i+1,colors.length-1)],offset=(y*w+x)*4;
      for(let c=0;c<3;c++)image.data[offset+c]=a[c]+(b[c]-a[c])*(t-i);
      image.data[offset+3]=255;
    }
  }
  plot.putImageData(image,0,0);
}

function setupAudioViews(url, sampleRate) {
  const wave=document.getElementById("wave"), spec=document.getElementById("spectrum"), note=document.getElementById("spectrum-note");
  const controls=document.querySelectorAll("[data-audio-view]");
  let renderPending;
  for (const button of controls) button.addEventListener("click",async()=>{
    const showSpec=button.dataset.audioView==="spectrum";
    for(const item of controls) item.setAttribute("aria-pressed",String(item===button));
    spec.hidden=!showSpec; note.hidden=!showSpec; wave.toggleAttribute("hidden",showSpec);
    if(!showSpec) return;
    if(!renderPending) {
      note.textContent="녹음 파일에서 주파수 분포를 계산하는 중입니다.";
      renderPending=renderSpectrogram(url,sampleRate,spec.querySelector("canvas"));
    }
    try {
      await renderPending;
      note.textContent="WAV 구간별 Hann FFT 512점 · 로그 주파수 · 색 범위 −90~−25 dBFS (정현파 피크 기준)";
    } catch {
      note.textContent="이 브라우저에서 WAV를 분석할 수 없습니다. 내려받은 원본에서도 주파수 분석이 가능합니다.";
      renderPending=undefined;
    }
  });
  const cursor=spec.querySelector("i");
  return fraction=>{ cursor.style.left=Math.min(99.7,Math.max(0,100*fraction))+"%"; };
}
