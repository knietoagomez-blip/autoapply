/* T51: Programs. Fellowships, ambassador roles, insight, accelerator, leadership and diversity programs,
   plus internships done by hand. Tracking only: there is no apply button on this screen, and these rows
   never reach the job tracker or apply.py. Data: GET /api/programs (from data/programs.db, filled by
   import_programs.py). Only my_status, my_notes and submitted_at can be changed here.
   Slot programs-top (M3) sits above the table. Only registers with HO at load; everything else runs later from the screen's view and bind. */
(()=>{
const PG={rows:null,for:null,loading:false,error:"",kind:"program",prio:null,open:new Set(),
  f:{type:"",status:"",priority:"",my:"",within:""},meta:{},files:[],folder:""};
const TYPE_L={ambassador:"Ambassador",fellowship:"Fellowship",insight:"Insight",accelerator:"Accelerator",leadership:"Leadership",diversity:"Diversity"};
const STATUS_L={open:"Open",opening_soon:"Opening soon",closed_monitor:"Closed, watching",already_applied:"Already applied",already_member:"Already a member"};
const PRIO_L={apply_now:"Apply now",apply_soon:"Apply soon",needs_my_check:"Needs my check",monitor:"Monitor"};
const MY_L={not_started:"Not started",in_progress:"In progress",submitted:"Submitted",declined:"Declined",not_eligible:"Not eligible"};
const PRIO=["apply_now","apply_soon","needs_my_check","monitor"];
const WORDS=["rolling","Needs Verification"];
const KINDS=[["program","Programs"],["internship","Internships (manual)"]];
const isDate=s=>/^\d{4}-\d{2}-\d{2}$/.test(s||"");
const pad=n=>String(n).padStart(2,"0");
const today=()=>{const d=new Date();return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`};
const utc=s=>Date.UTC(+s.slice(0,4),+s.slice(5,7)-1,+s.slice(8,10));
const daysTo=s=>Math.round((utc(s)-utc(today()))/864e5);
const https=u=>/^https:\/\//.test(u||"");
const dlRank=d=>isDate(d)?[0,d]:[1+(WORDS.includes(d)?WORDS.indexOf(d):WORDS.length),""];
/* default is the CSV's own order (urgent rows pinned on top by the person). Optional:
   priority, then real dates soonest first, rolling, Needs Verification, then the file's own order */
function byPriority(a,b){
  const pa=PRIO.indexOf(a.priority),pb=PRIO.indexOf(b.priority);
  if(pa!==pb)return (pa<0?9:pa)-(pb<0?9:pb);
  const da=dlRank(a.deadline),db=dlRank(b.deadline);
  if(da[0]!==db[0])return da[0]-db[0];
  if(da[1]!==db[1])return da[1]<db[1]?-1:1;
  return a.file_order-b.file_order;
}
const byFile=(a,b)=>a.file_order-b.file_order;

function badges(r){
  const out=[];
  if(isDate(r.deadline)&&r.my_status!=="submitted"){
    const n=daysTo(r.deadline);
    if(n<0)out.push(`<span class="pill pg-past">Past deadline</span>`);
    else if(n<=7)out.push(`<span class="pill pg-due">Due soon</span>`);
  }
  if(r.missing_from_latest_import)out.push(`<span class="pill pg-missing" title="Kept, with your notes. It isn't in the last file imported.">Not in latest CSV</span>`);
  return out.join("");
}
const dl=d=>isDate(d)?esc(fmtDate(d)):esc(d||"");
const link=(u,t)=>https(u)?`<a href="${esc(u)}" target="_blank" rel="noopener">${t}</a>`:t;

function shown(){
  const f=PG.f;
  return (PG.rows||[]).filter(r=>r.kind===PG.kind&&(!f.type||r.type===f.type)&&(!f.status||r.status===f.status)
    &&(!f.priority||r.priority===f.priority)&&(!f.my||r.my_status===f.my)
    &&(!f.within||(isDate(r.deadline)&&daysTo(r.deadline)>=0&&daysTo(r.deadline)<=+f.within)))
    .sort(PG.prio?byPriority:byFile);
}
const opt=(v,l,cur)=>`<option value="${esc(v)}" ${cur===v?"selected":""}>${esc(l)}</option>`;
const filt=(k,lab,map)=>`<select class="sel pgf" data-pgf="${k}" aria-label="${lab}">${opt("",lab+": all",PG.f[k])}${Object.entries(map).map(([v,l])=>opt(v,l,PG.f[k])).join("")}</select>`;

function detail(r){
  return `<tr class="pgdetail"><td colspan="11"><div class="pggrid">
    <div><div class="eyebrow">Eligibility</div><p class="pgtext">${esc(r.eligibility)||'<span class="s">Not given</span>'}</p></div>
    <div><div class="eyebrow">Notes</div><p class="pgtext" data-pgnotes>${esc(r.notes)||'<span class="s">None</span>'}</p></div>
    <div><div class="eyebrow">Apply through</div><p class="pgtext">${esc(r.application_platform)||'<span class="s">Not given</span>'}</p>
      <p class="s">From ${esc(r.source_file)}${r.imported_at?`, imported ${esc(fmtDate(r.imported_at))}`:""}</p></div>
    <div class="pgmine"><div class="eyebrow">Yours</div>
      <textarea class="pgnote" data-pgnote="${r.id}" maxlength="4000" aria-label="My notes" placeholder="Essay ideas, who wrote a recommendation, info session dates...">${esc(r.my_notes)}</textarea>
      <label class="s pgdate">Submitted on <input type="date" class="sel" data-pgsub="${r.id}" value="${esc(r.submitted_at)}"></label>
      <button class="btn small primary" data-pgsave="${r.id}">Save notes</button></div>
  </div></td></tr>`;
}

function table(list){
  if(!PG.rows)return `<div class="empty-state"><h3>Loading programs...</h3></div>`;
  const all=(PG.rows||[]).filter(r=>r.kind===PG.kind);
  if(!all.length)return `<div class="empty-state"><span class="empty-signal">${ic("doc")}</span><h3>No ${PG.kind==="program"?"programs":"internships"} yet</h3>
    <p>Put the CSV in <span class="kbd">${esc(PG.folder||"profiles/NAME/programs/")}</span>, then in Terminal run
    <span class="kbd">python import_programs.py --profile ${esc(S.person)} --kind ${PG.kind} FILE.csv</span>${PG.files.length?", or use Re-import above":""}.</p></div>`;
  if(!list.length)return `<div class="empty-state"><h3>Nothing matches these filters</h3><button class="btn" data-pgclear>Clear filters</button></div>`;
  return `<div class="tablebox"><table class="pgtable"><thead><tr><th>Name</th><th>Organization</th><th>Type</th><th>Deadline</th><th>Status</th><th>Priority</th><th>My status</th><th>Paid</th><th>Hours/week</th><th>Source</th><th style="width:40px"></th></tr></thead><tbody>
  ${list.map(r=>{const o=PG.open.has(r.id);return `<tr data-pgrow="${r.id}" class="${r.missing_from_latest_import?"pg-gone":""}">
    <td><div class="t">${link(r.url,esc(r.name))}</div></td><td>${esc(r.organization)}</td><td>${esc(TYPE_L[r.type]||r.type)}</td>
    <td class="date">${dl(r.deadline)}<div class="pgbadges">${badges(r)}</div></td>
    <td><span class="pill pgs pgs-${esc(r.status)}">${esc(STATUS_L[r.status]||r.status)}</span></td>
    <td><span class="pill pgp pgp-${esc(r.priority)}">${esc(PRIO_L[r.priority]||r.priority)}</span></td>
    <td><select class="sel pgmy" data-pgmy="${r.id}" aria-label="My status for ${esc(r.name)}">${Object.entries(MY_L).map(([v,l])=>opt(v,l,r.my_status)).join("")}</select></td>
    <td class="s">${esc(r.paid)}</td><td class="s">${esc(r.hours_per_week)}</td><td>${link(r.source_url,"Source "+ic("ext","width:13px;height:13px"))}</td>
    <td><button class="ibtn pgx" data-pgopen="${r.id}" aria-expanded="${o}" aria-label="${o?"Hide":"Show"} details for ${esc(r.name)}">${ic("chev",o?"transform:rotate(180deg)":"")}</button></td></tr>${o?detail(r):""}`}).join("")}
  </tbody></table></div>`;
}

function view(){
  if(PG.prio===null)PG.prio=!!localGet("pg_priority_sort");
  if(PG.for!==S.person&&!PG.loading)load();
  const list=shown(),n=k=>(PG.rows||[]).filter(r=>r.kind===k).length,f=PG.f;
  return `<div class="hero"><div><h1>Programs.</h1><p class="sub">Fellowships, ambassador roles, insight and leadership programs, and internships you apply to by hand. Tracking only: nothing here is ever auto-applied.</p></div>
    <div class="row">${PG.files.length?`<select class="sel" id="pgFile" aria-label="CSV to re-import">${PG.files.map(x=>opt(x,x,"")).join("")}</select><button class="btn" id="pgImport">${ic("doc")}Re-import</button>`:""}</div></div>
   ${HO.fill("programs-top")}
   ${PG.error?`<div class="needs" role="alert"><div class="what"><h2>Programs can't be loaded.</h2><p>${esc(PG.error)}</p></div></div>`:""}
   <div class="panel apps pgpanel"><div class="tabsbar">${KINDS.map(([k,l])=>`<button class="tab ${PG.kind===k?"on":""}" data-pgk="${k}">${l}<span class="c">${n(k)}</span></button>`).join("")}</div>
    <div class="pgbar">${filt("type","Type",TYPE_L)}${filt("status","Status",STATUS_L)}${filt("priority","Priority",PRIO_L)}${filt("my","My status",MY_L)}
     <select class="sel pgf" data-pgf="within" aria-label="Deadline within">${opt("","Any deadline",f.within)}${[7,14,30,60].map(d=>opt(String(d),`Due within ${d} days`,f.within)).join("")}</select>
     <label class="pgtoggle"><input type="checkbox" id="pgPrio" ${PG.prio?"checked":""}> Sort: priority first</label></div>
    ${table(list)}
    ${list.length?`<div class="tfoot"><span class="s">Showing ${list.length} of ${n(PG.kind)}. ${PG.prio?"Priority first, then the soonest deadline.":"In the CSV's own order."}</span></div>`:""}</div>`;
}

async function load(){
  const who=S.person;PG.loading=true;
  try{const j=await api("/api/programs");if(who!==S.person)return;
    PG.rows=j.rows;PG.files=j.files||[];PG.folder=j.folder||"";PG.error=""}
  catch(e){if(who!==S.person)return;PG.rows=[];PG.error=e.message}
  finally{PG.loading=false;PG.for=who}
  if(S.screen==="programs")render();
}
async function save(id,body,msg){
  try{const j=await api("/api/programs/annotate",{id,...body});
    const i=PG.rows.findIndex(r=>r.id===j.row.id);if(i>=0)PG.rows[i]=j.row;toast(msg);render();return true}
  catch(e){toast(e.message,true);return false}
}
function bind(){
  document.querySelectorAll("[data-pgk]").forEach(b=>b.onclick=()=>{PG.kind=b.dataset.pgk;render()});
  document.querySelectorAll("[data-pgf]").forEach(s=>s.onchange=()=>{PG.f[s.dataset.pgf]=s.value;render()});
  document.querySelectorAll("[data-pgclear]").forEach(b=>b.onclick=()=>{for(const k in PG.f)PG.f[k]="";render()});
  const pr=document.getElementById("pgPrio");if(pr)pr.onchange=()=>{PG.prio=pr.checked;localSet("pg_priority_sort",pr.checked?"1":"");render()};
  document.querySelectorAll("[data-pgopen]").forEach(b=>b.onclick=()=>{const id=+b.dataset.pgopen;PG.open.has(id)?PG.open.delete(id):PG.open.add(id);render()});
  document.querySelectorAll("[data-pgmy]").forEach(s=>s.onchange=()=>{
    const r=PG.rows.find(x=>x.id===+s.dataset.pgmy),body={my_status:s.value};
    if(s.value==="submitted"&&r&&!r.submitted_at)body.submitted_at=today();
    save(+s.dataset.pgmy,body,"Saved")});
  document.querySelectorAll("[data-pgsave]").forEach(b=>b.onclick=()=>{const id=b.dataset.pgsave;
    save(+id,{my_notes:document.querySelector(`[data-pgnote="${id}"]`).value,submitted_at:document.querySelector(`[data-pgsub="${id}"]`).value},"Notes saved")});
  const imp=document.getElementById("pgImport");
  if(imp)imp.onclick=async()=>{const file=document.getElementById("pgFile").value;imp.disabled=true;
    try{const j=await api("/api/programs/import",{file}),s=j.summary;
      toast(`${s.inserted} added, ${s.updated} updated, ${s.unchanged} unchanged${s.rejected_rows?`, ${s.rejected_rows} rejected`:""}${s.flagged_missing?`, ${s.flagged_missing} not in the file`:""}`,!!s.rejected_rows);
      PG.for=null;await load()}
    catch(e){toast(e.message,true)}finally{imp.disabled=false}};
}

/* M3: the Suggested early programs card asks for a fresh list after it adds one */
HO.programsReload=()=>{PG.for=null;if(S.screen==="programs")render()};
HO.on("person",()=>{PG.rows=null;PG.for=null;PG.open.clear();PG.error=""});
HO.screen("programs","Programs",'<path d="M12 3 3 8l9 5 9-5z"/><path d="M7 10.5V16c0 1.5 2.2 3 5 3s5-1.5 5-3v-5.5M21 8v6"/>',view,bind,"apps");
})();
