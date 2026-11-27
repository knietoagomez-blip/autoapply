/* T41: closing dates. Badges, "Set closing date", the Closing soon card, HO.data.closingSoon and one reminder a day.
   Only registers with HO at load; everything else runs later from slots and events. */
(()=>{
const MN=["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
const GONE=["skipped","ineligible"];
const pad=n=>String(n).padStart(2,"0");
const todayStr=()=>{const d=new Date();return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`};
const ok=s=>/^\d{4}-\d{2}-\d{2}$/.test(s||"");
const utc=s=>Date.UTC(+s.slice(0,4),+s.slice(5,7)-1,+s.slice(8,10));
const daysTo=s=>Math.round((utc(s)-utc(todayStr()))/86400000);
const short=s=>`${MN[+s.slice(5,7)-1]} ${+s.slice(8,10)}`;
/* a job still open to the person: not sent, not skipped */
const open=r=>ok(r.closes)&&!SENT.includes(r.status)&&!GONE.includes(r.status);
const inDays=n=>n<=0?"today":n===1?"tomorrow":`in ${n} days`;
const byDate=(a,b)=>a.closes.localeCompare(b.closes);
const within=n=>(S.rows||[]).filter(r=>open(r)&&daysTo(r.closes)>=0&&daysTo(r.closes)<=n).sort(byDate);

HO.data.closingSoon=[];

HO.slot("row-badges",({row:r})=>{
  if(!open(r))return "";
  const n=daysTo(r.closes);
  if(n<0)return `<span class="pill dl dl-past" title="The posting may still be open">Closed ${esc(short(r.closes))}?</span>`;
  const txt=n===0?"Closes today":n===1?"Closes tomorrow":`Closes in ${n} days`;
  return `<span class="pill dl ${n<=2?"dl-bad":n<=7?"dl-warn":"dl-ok"}" title="Closing date: ${esc(short(r.closes))}">${esc(txt)}</span>`;
},40);

HO.slot("row-menu",({row:r})=>`<button data-dl="${esc(r.url)}">${ok(r.closes)?"Change closing date":"Set closing date"} ${ic("pen","width:15px;height:15px")}</button>`,40);

HO.slot("overview-side",()=>{
  const list=within(14).slice(0,5);
  if(!list.length)return "";
  return `<div class="panel dlcard"><div class="eyebrow">Closing soon</div>${list.map(r=>{const n=daysTo(r.closes);
    return `<div class="dlrow"><div class="dlinfo"><div class="t">${esc(r.title||"(no title)")}</div>
      <div class="s">${esc(r.firm||"")} · <span class="${n<=2?"dl-bad-t":n<=7?"dl-warn-t":""}">${inDays(n)}</span></div></div>
      <button class="btn" data-dlapply="${esc(r.url)}" ${running()||applyBlocked(r)?"disabled":""}>Apply</button></div>`}).join("")}</div>`;
},40);

function dialog(){
  let d=document.getElementById("dlDlg");
  if(d)return d;
  d=document.createElement("dialog");d.className="note";d.id="dlDlg";d.setAttribute("aria-labelledby","dlTitle");
  d.innerHTML=`<h2 id="dlTitle">Closing date</h2><div class="s" id="dlFor"></div>
    <label class="dllabel">Last day to apply<input type="date" id="dlDate" class="sel"></label>
    <div class="row"><button class="btn" id="dlClear">Clear</button><button class="btn" id="dlCancel">Cancel</button><button class="btn primary" id="dlSave">Save</button></div>`;
  document.body.appendChild(d);
  return d;
}
function editDate(url){
  const r=(S.rows||[]).find(x=>x.url===url);if(!r)return;
  document.querySelectorAll("details.more[open]").forEach(x=>x.open=false);
  const d=dialog(),inp=d.querySelector("#dlDate");
  d.querySelector("#dlFor").textContent=[r.title,r.firm].filter(Boolean).join(" · ")||r.url;
  inp.value=ok(r.closes)?r.closes:"";
  const save=async v=>{if(await annotate(url,{closes:v},v?"Closing date saved":"Closing date cleared"))d.close()};
  d.querySelector("#dlSave").onclick=()=>{if(!ok(inp.value))return toast("Pick a date first.",true);save(inp.value)};
  d.querySelector("#dlClear").onclick=()=>save("");
  d.querySelector("#dlCancel").onclick=()=>d.close();
  d.showModal();inp.focus();
}

HO.on("render",()=>{
  document.querySelectorAll("[data-dl]").forEach(b=>b.onclick=()=>editDate(b.dataset.dl));
  document.querySelectorAll("[data-dlapply]").forEach(b=>b.onclick=()=>begin("/api/apply",{urls:[b.dataset.dlapply]}));
});

/* one reminder a day per person, for jobs that close within 3 days */
function remind(){
  const key="deadline_ping_"+S.person,day=todayStr();
  if(!S.person||localGet(key)===day)return;
  const list=within(3);if(!list.length)return;
  localSet(key,day);
  const firms=[...new Set(list.map(r=>r.firm).filter(Boolean))].slice(0,3).join(", ");
  const last=list[list.length-1].closes;
  HO.notify("deadline",`${list.length} posting${list.length>1?"s":""} close soon`,`${firms}: by ${short(last)}`,{screen:"apps"});
}
HO.on("tracker",()=>{HO.data.closingSoon=within(7);remind()});
})();
