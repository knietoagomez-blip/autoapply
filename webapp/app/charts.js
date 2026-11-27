/* Overview charts (chunk B). Hand-built SVG, no library. Reads S.rows plus HO.history() (sent dates). */
(function(){
const WEEKS=12;
const MON=["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
const ch={p:null,data:null};
const chartOpen=()=>localGet("chart_open")==="1";
const pd=s=>{const m=/^(\d{4})-(\d{2})-(\d{2})/.exec(s||"");return m?new Date(+m[1],+m[2]-1,+m[3]):null};
const monday=d=>{const x=new Date(d.getFullYear(),d.getMonth(),d.getDate());x.setDate(x.getDate()-((x.getDay()+6)%7));return x};
const key=d=>d.getFullYear()+"-"+String(d.getMonth()+1).padStart(2,"0")+"-"+String(d.getDate()).padStart(2,"0");
const lab=d=>MON[d.getMonth()]+" "+d.getDate();
const SENTS=["submitted","submitted?","check"];

function weekData(){
  const start=monday(new Date());start.setDate(start.getDate()-7*(WEEKS-1));
  const w=[];for(let i=0;i<WEEKS;i++){const d=new Date(start);d.setDate(d.getDate()+7*i);w.push({d,k:key(d),sent:0,found:0,now:i===WEEKS-1})}
  const at=Object.fromEntries(w.map(x=>[x.k,x]));
  const put=(s,f)=>{const d=pd(s);if(!d)return;const x=at[key(monday(d))];if(x)x[f]++};
  const jobs=(ch.data&&ch.data.jobs)||{};
  for(const u in jobs)if(jobs[u].sent)put(jobs[u].sent,"sent");
  for(const r of S.rows)put(r.found,"found");
  return w;
}
const nice=m=>Math.max(3,Math.ceil(m/3)*3);  // top of the axis: a multiple of 3 so the 3 gridlines land on whole numbers

function weekly(w){
  const W=640,H=230,L=34,R=8,T=10,B=26,pw=W-L-R,ph=H-T-B;
  const top=nice(Math.max(1,...w.map(x=>Math.max(x.sent,x.found))));
  const y=v=>T+ph-v/top*ph,bw=pw/WEEKS,step=bw*.56;
  const total=w.reduce((a,x)=>a+x.sent,0);
  let g="";
  for(let i=0;i<=3;i++){const v=top*i/3;g+=`<line class="grid" x1="${L}" x2="${W-R}" y1="${y(v)}" y2="${y(v)}"/><text class="ax" x="${L-6}" y="${y(v)+4}" text-anchor="end">${Math.round(v*10)/10}</text>`}
  const cols=w.map((x,i)=>{
    const cx=L+bw*i+bw/2,h=x.sent/top*ph,tip=`Week of ${lab(x.d)}: ${x.sent} sent, ${x.found} found`;
  return `${x.now?`<rect class="now" x="${L+bw*i}" y="${T}" width="${bw}" height="${ph}" rx="6"/>`:""}
    <g class="wk${x.now?" on":""}" tabindex="0" role="img" aria-label="${esc(tip)}" data-tip="${esc(tip)}" data-x="${cx}" data-y="${y(Math.max(x.sent,x.found))}">
      <rect class="hit" x="${L+bw*i}" y="${T}" width="${bw}" height="${ph}" rx="6"/>
      ${x.sent?`<path class="wbar" d="M${cx-step/2},${T+ph}V${T+ph-h+Math.min(4,h)}Q${cx-step/2},${T+ph-h} ${cx-step/2+Math.min(4,step/2)},${T+ph-h}H${cx+step/2-Math.min(4,step/2)}Q${cx+step/2},${T+ph-h} ${cx+step/2},${T+ph-h+Math.min(4,h)}V${T+ph}Z"/>`:""}
    </g>
    ${i%2===(WEEKS-1)%2?`<text class="ax" x="${cx}" y="${H-6}" text-anchor="middle">${lab(x.d)}</text>`:""}`}).join("");
  const pts=w.map((x,i)=>[L+bw*i+bw/2,y(x.found)]);
  const line=`<path class="fline" d="${pts.map((p,i)=>(i?"L":"M")+p[0]+","+p[1]).join("")}"/>`+pts.map(p=>`<circle class="fdot" cx="${p[0]}" cy="${p[1]}" r="4"/>`).join("");
  const summary=`Applications sent and jobs found per week, last ${WEEKS} weeks. ${total} sent in total.`;
  return `<svg class="wk-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(summary)}"><defs><linearGradient id="sentGlow" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="var(--ok)"/><stop offset="1" stop-color="var(--ok)" stop-opacity=".24"/></linearGradient></defs>${g}${cols}${line}</svg>
   <table class="vh"><caption>${esc(summary)}</caption><thead><tr><th>Week of</th><th>Sent</th><th>Found</th></tr></thead><tbody>${w.map(x=>`<tr><td>${lab(x.d)}</td><td>${x.sent}</td><td>${x.found}</td></tr>`).join("")}</tbody></table>`;
}

const GROUPS=[
  {id:"new",label:"To apply",f:"new",c:"var(--info)",is:r=>view(r)==="new"},
  {id:"review",label:"Needs review",f:"review",c:"var(--accent)",is:r=>view(r)==="review",gated:1},
  {id:"reviewed",label:"At review",f:"reviewed",c:"var(--warn)",is:r=>r.status==="reviewed"},
  {id:"sent",label:"Sent",f:"submitted",c:"var(--ok)",is:r=>SENTS.includes(r.status)},
  {id:"hand",label:"Needs a hand",f:"attn",c:"var(--bad)",is:r=>["manual","retry_later","error"].includes(r.status)},
  {id:"skipped",label:"Skipped",f:"skipped",c:"var(--grey)",is:r=>r.status==="skipped"},
  {id:"ineligible",label:"Ineligible",f:"ineligible",c:"var(--muted)",is:r=>r.status==="ineligible",gated:1},
];
function breakdownData(){
  const R=S.rows;
  const gs=GROUPS.filter(g=>!g.gated||S.approval).map(g=>({...g,n:R.filter(g.is).length}));
  return {gs,total:R.length,sent:gs.find(g=>g.id==="sent").n,int:R.filter(isInt).length};
}
function breakdown(){
  const {gs,total,sent,int}=breakdownData();
  const pct=n=>total?Math.round(n/total*100):0;
  return `<div class="panel chart-card" id="statusChart"><span class="eyebrow">Where things stand</span>
   <div class="sb-total"><strong>${sent}</strong><span>${sent===1?"application":"applications"} sent</span></div>
   <div class="sb-bar" role="img" aria-label="${esc(gs.filter(g=>g.n).map(g=>g.n+" "+g.label).join(", "))}">${gs.filter(g=>g.n).map(g=>`<b style="--c:${g.c};flex:${g.n} 1 0" title="${esc(g.label)}: ${g.n}"></b>`).join("")}</div>
   <div class="sb-leg">${gs.map(g=>`<button data-chart-f="${g.f}"><i style="--c:${g.c}"></i><span>${esc(g.label)}</span><span class="n">${g.n}</span><span class="p">${pct(g.n)}%</span></button>`).join("")}</div>
   <p class="sb-int">${int} interviewing</p></div>`;
}

function charts(){
  if(!S.rows.length)return "";
  if(!HO._h||HO._h!==ch.p){if(ch.who!==S.person){ch.who=S.person;ch.data=null}  // keep the old numbers on screen while a refresh is in flight
    const p=ch.p=HO._h=HO._h||HO.history();
    p.then(d=>{if(ch.p===p){ch.data=d;if(S.screen==="overview")render()}}).catch(e=>console.error("charts",e))}
  const w=weekData(),sent=w.reduce((a,x)=>a+x.sent,0)+0;
  const any=ch.data&&Object.values(ch.data.jobs||{}).some(j=>j.sent);
  const open=chartOpen();
  return `<section class="chart-suite"><div class="chart-suite-head"><div><span class="eyebrow">Signals</span><span class="chart-suite-summary">${sent} sent in the last ${WEEKS} weeks</span></div>
   <button class="chart-toggle" type="button" aria-expanded="${open}" aria-controls="chartContent">${open?"Hide charts":"Show charts"}<span aria-hidden="true">${open?"−":"+"}</span></button></div>
   <div id="chartContent" class="chart-content${open?" open":""}" ${open?"":"hidden"}><div class="charts"><div class="panel chart-card" id="weeklyChart"><span class="eyebrow">Last ${WEEKS} weeks</span><h2>Applications over time</h2>
    <div class="chart-legend-line"><span><i class="sent"></i>Sent</span><span><i class="found"></i>Found</span></div>
    ${any||!ch.data?"":`<p class="chart-empty">Your chart starts with your first application.</p>`}
    ${weekly(w)}<div class="chart-tip" id="chartTip" aria-hidden="true"></div>
    <p class="chart-note">Sent dates are when HandsOff first saw the status. Imported and older jobs use the date found.</p></div>${breakdown()}</div></div></section>`;
}
function bind(){
  const tip=document.getElementById("chartTip");
  document.querySelectorAll("#weeklyChart .wk").forEach(g=>{
    const show=()=>{const svg=g.ownerSVGElement,r=svg.getBoundingClientRect(),k=r.width/640,card=svg.closest(".chart-card").getBoundingClientRect();
      tip.textContent=g.dataset.tip;tip.style.left=(r.left-card.left+ +g.dataset.x*k)+"px";tip.style.top=(r.top-card.top+ +g.dataset.y*k-8)+"px";tip.classList.add("show")};
    const hide=()=>tip.classList.remove("show");
    g.onmouseenter=g.onfocus=show;g.onmouseleave=g.onblur=hide;
  });
  document.querySelectorAll("[data-chart-f]").forEach(b=>b.onclick=()=>{S.filter=b.dataset.chartF;go("apps")});
}
HO.slot("overview-after-stats",charts,50);
HO.on("render",s=>{if(s==="overview"){bind();const b=document.querySelector(".chart-toggle");if(b)b.onclick=()=>{const on=!chartOpen();localSet("chart_open",on?"1":"0");render()}}});
HO.charts={weekData,breakdownData};
})();
