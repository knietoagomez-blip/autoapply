/* R22: Calendar. A month grid of deadlines (job closing dates and Programs), interview dates and contact follow-ups (from Firms),
   plus "Export .ics" for a calendar app. PageUp / PageDown or the arrow buttons change the month.
   Data: GET /api/calendar, GET /api/calendar.ics. */
(()=>{
const CA={events:null,for:null,loading:false,error:"",y:null,m:null,at:0};
const pad=n=>String(n).padStart(2,"0");
const MONTHS=["January","February","March","April","May","June","July","August","September","October","November","December"];
const DAYS=["Mon","Tue","Wed","Thu","Fri","Sat","Sun"];
const KIND={deadline:"Deadline",interview:"Interview",followup:"Follow up",assessment:"Assessment due",opens:"Opens (est.)"};  /* job closing dates come as "deadline" (T11) */
/* Later features: HO.calendarKind(key,label) adds a kind (style it with .cal-<key> in your own css);
   HO.calendarFilter is an array of fn(event)->bool, an event is drawn only when every one says true. */
HO.calendarKind=(key,label)=>{if(/^[a-z][a-z0-9_]*$/.test(key||"")&&label)KIND[key]=String(label)};
HO.calendarFilter=HO.calendarFilter||[];
const shown=()=>(CA.events||[]).filter(e=>HO.calendarFilter.every(f=>{try{return f(e)!==false}catch(_){return true}}));
const kindName=k=>KIND[k]||"Other";
const todayStr=()=>{const d=new Date();return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`};
function ensure(){if(CA.y===null){const d=new Date();CA.y=d.getFullYear();CA.m=d.getMonth()}}
function shift(n){ensure();const d=new Date(CA.y,CA.m+n,1);CA.y=d.getFullYear();CA.m=d.getMonth()}
function grid(){
  const first=new Date(CA.y,CA.m,1),lead=(first.getDay()+6)%7,days=new Date(CA.y,CA.m+1,0).getDate();
  const by={};for(const e of shown())(by[e.date] ||= []).push(e);
  const cells=[];for(let i=0;i<lead;i++)cells.push('<div class="cal-cell cal-blank" aria-hidden="true"></div>');
  const t=todayStr();
  for(let d=1;d<=days;d++){const k=`${CA.y}-${pad(CA.m+1)}-${pad(d)}`,ev=by[k]||[];
    cells.push(`<div class="cal-cell ${k===t?"cal-today":""}" role="gridcell" aria-label="${esc(`${MONTHS[CA.m]} ${d}${ev.length?`, ${ev.length} item${ev.length===1?"":"s"}`:""}`)}">
      <span class="cal-n">${d}</span>${ev.map(e=>`<span class="cal-ev cal-${e.kind}" title="${esc(e.title)}">${esc(kindName(e.kind))}: ${esc(e.firm||e.title)}</span>`).join("")}</div>`)}
  while(cells.length%7)cells.push('<div class="cal-cell cal-blank" aria-hidden="true"></div>');
  const rows=[];for(let i=0;i<cells.length;i+=7)rows.push(`<div class="cal-row" role="row">${cells.slice(i,i+7).join("")}</div>`);
  return `<div class="cal-grid" role="grid" aria-labelledby="calTitle"><div class="cal-row cal-head" role="row">${DAYS.map(d=>`<div role="columnheader">${d}</div>`).join("")}</div>${rows.join("")}</div>`;
}
function list(){
  const pre=`${CA.y}-${pad(CA.m+1)}-`,ev=shown().filter(e=>e.date.startsWith(pre));
  if(!ev.length)return '<p class="s cal-empty">Nothing this month.</p>';
  return `<ul class="cal-list">${ev.map(e=>`<li><span class="cal-dot cal-${e.kind}" aria-hidden="true"></span><span class="cal-date">${esc(fmtDate(e.date))}</span><span>${/^https:\/\//.test(e.url)?`<a href="${esc(e.url)}" target="_blank" rel="noopener">${esc(e.title)}</a>`:esc(e.title)}${/^https:\/\//.test(e.prep_url||"")?` <a class="cal-prep" href="${esc(e.prep_url)}" target="_blank" rel="noopener">Prep</a>`:""}</span></li>`).join("")}</ul>`;
}
function view(){
  ensure();
  if((CA.for!==S.person||Date.now()-CA.at>15000)&&!CA.loading)load();  // notes saved on Firms show up on return
  const href=`/api/calendar.ics?person=${encodeURIComponent(S.person||"")}&token=${encodeURIComponent(TOKEN)}`;
  return `<div class="hero"><div><h1>Calendar.</h1><p class="sub">Deadlines, your interviews and when to follow up with contacts.</p></div>
    <div class="row"><a class="btn" id="calIcs" download href="${href}">Export .ics</a></div></div>
   ${CA.error?`<div class="needs" role="alert"><div class="what"><h2>The calendar can't be loaded.</h2><p>${esc(CA.error)}</p></div></div>`:""}
   <div class="panel cal-panel" id="calPanel" tabindex="-1">
    <div class="cal-bar"><button class="btn small" type="button" data-cal="-1" aria-label="Previous month">←</button>
     <h2 id="calTitle" aria-live="polite">${MONTHS[CA.m]} ${CA.y}</h2>
     <button class="btn small" type="button" data-cal="1" aria-label="Next month">→</button>
     <button class="btn small" type="button" data-cal="0">Today</button>
     <span class="cal-legend s">${Object.keys(KIND).map(k=>`<span class="cal-dot cal-${k}"></span>${esc(KIND[k])}`).join(" ")}</span></div>
    ${CA.events===null?'<p class="s">Loading…</p>':grid()+list()}</div>`;
}
async function load(){
  const who=S.person;CA.loading=true;
  try{const j=await api("/api/calendar");if(who!==S.person)return;CA.events=j.events;CA.error=""}
  catch(e){if(who!==S.person)return;CA.events=[];CA.error=e.message}
  finally{CA.loading=false;CA.for=who;CA.at=Date.now()}
  if(S.screen==="calendar")render();
}
function go(n,focusSel){if(n===0){CA.y=null;ensure()}else shift(n);render();document.querySelector(focusSel)?.focus()}
function bind(){
  document.querySelectorAll("[data-cal]").forEach(b=>b.onclick=()=>go(+b.dataset.cal,`[data-cal="${b.dataset.cal}"]`));
  const p=document.getElementById("calPanel");
  if(p)p.onkeydown=e=>{if(e.key==="PageUp"){e.preventDefault();go(-1,"#calPanel")}else if(e.key==="PageDown"){e.preventDefault();go(1,"#calPanel")}};
}
HO.on("person",()=>{CA.events=null;CA.for=null;CA.error=""});
let last=0;HO.on("tracker",()=>{if(S.screen==="calendar"&&!CA.loading&&Date.now()-last>30000){last=Date.now();load()}});
HO.screen("calendar","Calendar",'<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 10h18"/>',view,bind,"firms");
})();
