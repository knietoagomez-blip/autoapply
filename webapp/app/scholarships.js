/* Scholarships. Tracking only: there is no apply button on this screen, and these rows never reach the job
   tracker or apply.py. Data: GET /api/scholarships (their own tables in data/programs.db, filled by
   import_scholarships.py). Only my_status, my_notes and submitted_at can be changed here.
   One line per scholarship, showing its newest year; earlier years are in the details.
   Only registers with HO at load; everything else runs later from the screen's view and bind. */
(()=>{
const SC={rows:null,for:null,loading:false,error:"",open:new Set(),
  f:{status:"",within:"",award:"",my:""},files:[],folder:""};
const STATUS_L={open:"Open",opening_soon:"Opening soon",closed_monitor:"Closed, watching"};
const AWARD_L={cash:"Cash",noncash:"Not cash",fellowship:"Fellowship"};
const PRIO_L={apply_now:"Apply now",apply_soon:"Apply soon",needs_my_check:"Needs my check",monitor:"Monitor"};
const MY_L={not_started:"Not started",in_progress:"In progress",submitted:"Submitted",declined:"Declined",not_eligible:"Not eligible"};
const DUE_L={"7":"Due within 7 days","14":"Due within 14 days","30":"Due within 30 days","60":"Due within 60 days",past:"Past deadline",rolling:"Rolling",unverified:"Needs Verification"};
const isDate=s=>/^\d{4}-\d{2}-\d{2}$/.test(s||"");
const pad=n=>String(n).padStart(2,"0");
const today=()=>{const d=new Date();return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`};
const utc=s=>Date.UTC(+s.slice(0,4),+s.slice(5,7)-1,+s.slice(8,10));
const daysTo=s=>Math.round((utc(s)-utc(today()))/864e5);
const https=u=>/^https:\/\//.test(u||"");
const money=v=>"$"+Number(v).toLocaleString("en-US");
/* the newest year the latest file still has; if it has none, the newest one */
const cur=r=>r.cycles.find(c=>!c.missing_from_latest_import)||r.cycles[0]||{};

function award(r){
  const a=r.award_min,b=r.award_max;
  if(a&&b)return a===b?money(a):`${money(a)} to ${money(b)}`;
  if(b)return `Up to ${money(b)}`;
  if(a)return `From ${money(a)}`;
  return "Amount not listed";
}
function dueMatch(d,want){
  if(!want)return true;
  if(want==="rolling")return d==="rolling";
  if(want==="unverified")return d==="Needs Verification";
  if(!isDate(d))return false;
  const n=daysTo(d);
  return want==="past"?n<0:n>=0&&n<=+want;
}
function badges(r,c){
  const out=[];
  if(isDate(c.deadline)&&c.my_status!=="submitted"){
    const n=daysTo(c.deadline);
    if(n<0)out.push(`<span class="pill sc-past">Past deadline</span>`);
    else if(n<=7)out.push(`<span class="pill sc-due">Due soon</span>`);
  }
  if(r.missing_from_latest_import||c.missing_from_latest_import)out.push(`<span class="pill sc-missing" title="Kept, with your notes. It isn't in the last file imported.">Not in latest CSV</span>`);
  return out.join("");
}
const dl=d=>isDate(d)?esc(fmtDate(d)):esc(d||"");
const link=(u,t)=>https(u)?`<a href="${esc(u)}" target="_blank" rel="noopener">${t}</a>`:t;

function shown(){
  const f=SC.f;
  return (SC.rows||[]).filter(r=>{const c=cur(r);
    return (!f.status||c.status===f.status)&&dueMatch(c.deadline,f.within)&&(!f.award||r.award_type===f.award)&&(!f.my||c.my_status===f.my)});
}
const opt=(v,l,sel)=>`<option value="${esc(v)}" ${sel===v?"selected":""}>${esc(l)}</option>`;
const filt=(k,lab,map,all)=>`<select class="sel" data-scf="${k}" aria-label="${lab}">${opt("",all||lab+": all",SC.f[k])}${Object.entries(map).map(([v,l])=>opt(v,l,SC.f[k])).join("")}</select>`;
const none=t=>`<span class="s">${t}</span>`;
const fact=(l,v)=>`<div class="scfact"><dt>${l}</dt><dd>${v}</dd></div>`;
const yesNo=v=>v==="yes"?"Yes":v==="no"?"No":none("Not stated");

function detail(r){
  const c=cur(r),others=r.cycles.filter(x=>x.id!==c.id);
  return `<tr class="scdetail"><td colspan="9"><div class="scgrid">
    <div><div class="eyebrow">Award</div><dl>${fact("Amount",esc(award(r)))}${fact("Kind",esc(AWARD_L[r.award_type]||r.award_type))}${fact("Renewable",yesNo(r.renewable))}</dl>
      <div class="eyebrow">Dates (${esc(String(c.year))})</div><dl>${fact("Deadline",dl(c.deadline))}${fact("Last verified",c.last_verified?esc(fmtDate(c.last_verified)):none("Not verified yet"))}</dl>
      <p class="sctext">${link(r.url,"Official page "+ic("ext","width:13px;height:13px"))}${https(r.source_url)&&r.source_url!==r.url?"<br>"+link(r.source_url,"Source "+ic("ext","width:13px;height:13px")):""}</p></div>
    <div><div class="eyebrow">Eligibility</div><p class="sctext" data-scelig>${esc(r.eligibility)||none("Not given")}</p></div>
    <div><div class="eyebrow">Requirements</div><dl>${fact("Financial need",yesNo(r.need_based))}${fact("Recommendations",esc(r.recommendations)||none("Not stated"))}</dl>
      <p class="sctext" data-scnotes>${esc(r.notes)||none("No notes")}</p>
      <p class="s">From ${esc(r.source_file)}${r.imported_at?`, imported ${esc(fmtDate(r.imported_at))}`:""}</p></div>
    <div class="scmine"><div class="eyebrow">Yours (${esc(String(c.year))})</div>
      <textarea class="scnote" data-scnote="${c.id}" maxlength="4000" aria-label="My notes" placeholder="Essay ideas, who is writing a recommendation...">${esc(c.my_notes)}</textarea>
      <label class="s scdate">Submitted on <input type="date" class="sel" data-scsub="${c.id}" value="${esc(c.submitted_at)}"></label>
      <button class="btn small primary" data-scsave="${c.id}">Save notes</button>
      ${others.length?`<div class="eyebrow">Other years</div><ul class="scyears">${others.map(x=>`<li><b>${esc(String(x.year))}</b>: ${dl(x.deadline)}, ${esc(MY_L[x.my_status]||x.my_status)}${x.submitted_at?`, submitted ${esc(fmtDate(x.submitted_at))}`:""}${x.my_notes?`<div class="sctext">${esc(x.my_notes)}</div>`:""}</li>`).join("")}</ul>`:""}</div>
  </div></td></tr>`;
}

function table(list){
  if(!SC.rows)return `<div class="empty-state"><h3>Loading scholarships...</h3></div>`;
  if(!SC.rows.length)return `<div class="empty-state"><span class="empty-signal">${ic("doc")}</span><h3>No scholarships yet</h3>
    <p>Put the CSV in <span class="kbd">${esc(SC.folder||"profiles/NAME/scholarships/")}</span>, then in Terminal run
    <span class="kbd">python import_scholarships.py --profile ${esc(S.person)} FILE.csv</span>${SC.files.length?", or use Re-import above":""}.</p></div>`;
  if(!list.length)return `<div class="empty-state"><h3>Nothing matches these filters</h3><button class="btn" data-scclear>Clear filters</button></div>`;
  return `<div class="tablebox"><table class="sctable"><thead><tr><th>Name</th><th>Organization</th><th>Award</th><th>Kind</th><th>Deadline</th><th>Status</th><th>Priority</th><th>My status</th><th style="width:40px"></th></tr></thead><tbody>
  ${list.map(r=>{const o=SC.open.has(r.id),c=cur(r);return `<tr data-scrow="${r.id}" class="${r.missing_from_latest_import?"sc-gone":""}">
    <td><div class="t">${link(r.url,esc(r.name))}</div></td><td>${esc(r.organization)}</td><td>${esc(award(r))}</td><td class="s">${esc(AWARD_L[r.award_type]||r.award_type)}</td>
    <td class="date">${dl(c.deadline)}<div class="scbadges">${badges(r,c)}</div></td>
    <td><span class="pill scs scs-${esc(c.status)}">${esc(STATUS_L[c.status]||c.status)}</span></td>
    <td><span class="pill scs scp-${esc(c.priority)}">${esc(PRIO_L[c.priority]||c.priority)}</span></td>
    <td><select class="sel scmy" data-scmy="${c.id}" aria-label="My status for ${esc(r.name)}">${Object.entries(MY_L).map(([v,l])=>opt(v,l,c.my_status)).join("")}</select></td>
    <td><button class="ibtn scx" data-scopen="${r.id}" aria-expanded="${o}" aria-label="${o?"Hide":"Show"} details for ${esc(r.name)}">${ic("chev",o?"transform:rotate(180deg)":"")}</button></td></tr>${o?detail(r):""}`}).join("")}
  </tbody></table></div>`;
}

function view(){
  if(SC.for!==S.person&&!SC.loading)load();
  const list=shown(),total=(SC.rows||[]).length;
  return `<div class="hero"><div><h1>Scholarships.</h1><p class="sub">Scholarships you apply to by hand. Tracking only: nothing here is ever auto-applied.</p></div>
    <div class="row">${SC.files.length?`<select class="sel" id="scFile" aria-label="Scholarship CSV to re-import">${SC.files.map(x=>opt(x,x,"")).join("")}</select><button class="btn" id="scImport">${ic("doc")}Re-import</button>`:""}</div></div>
   ${SC.error?`<div class="needs" role="alert"><div class="what"><h2>Scholarships can't be loaded.</h2><p>${esc(SC.error)}</p></div></div>`:""}
   <div class="panel apps scpanel">
    <div class="scbar">${filt("status","Status",STATUS_L)}${filt("within","Deadline",DUE_L,"Any deadline")}${filt("award","Cash or not",AWARD_L)}${filt("my","My status",MY_L)}</div>
    ${table(list)}
    ${list.length?`<div class="tfoot"><span class="s">Showing ${list.length} of ${total}, in the CSV's own order.</span></div>`:""}</div>`;
}

async function load(){
  const who=S.person;SC.loading=true;
  try{const j=await api("/api/scholarships");if(who!==S.person)return;
    SC.rows=j.rows;SC.files=j.files||[];SC.folder=j.folder||"";SC.error=""}
  catch(e){if(who!==S.person)return;SC.rows=[];SC.error=e.message}
  finally{SC.loading=false;SC.for=who}
  if(S.screen==="scholarships")render();
}
async function save(id,body,msg){
  try{const j=await api("/api/scholarships/annotate",{cycle_id:id,...body});
    for(const r of SC.rows){const i=r.cycles.findIndex(c=>c.id===j.cycle.id);if(i>=0)r.cycles[i]=j.cycle}
    toast(msg);render()}
  catch(e){toast(e.message,true)}
}
function bind(){
  document.querySelectorAll("[data-scf]").forEach(s=>s.onchange=()=>{SC.f[s.dataset.scf]=s.value;render()});
  document.querySelectorAll("[data-scclear]").forEach(b=>b.onclick=()=>{for(const k in SC.f)SC.f[k]="";render()});
  document.querySelectorAll("[data-scopen]").forEach(b=>b.onclick=()=>{const id=+b.dataset.scopen;SC.open.has(id)?SC.open.delete(id):SC.open.add(id);render()});
  document.querySelectorAll("[data-scmy]").forEach(s=>s.onchange=()=>{
    const id=+s.dataset.scmy,c=SC.rows.flatMap(r=>r.cycles).find(x=>x.id===id),body={my_status:s.value};
    if(s.value==="submitted"&&c&&!c.submitted_at)body.submitted_at=today();
    save(id,body,"Saved")});
  document.querySelectorAll("[data-scsave]").forEach(b=>b.onclick=()=>{const id=b.dataset.scsave;
    save(+id,{my_notes:document.querySelector(`[data-scnote="${id}"]`).value,submitted_at:document.querySelector(`[data-scsub="${id}"]`).value},"Notes saved")});
  const imp=document.getElementById("scImport");
  if(imp)imp.onclick=async()=>{const file=document.getElementById("scFile").value;imp.disabled=true;
    try{const j=await api("/api/scholarships/import",{file}),s=j.summary;
      toast(`${s.inserted} added, ${s.updated} updated, ${s.unchanged} unchanged${s.rejected_rows?`, ${s.rejected_rows} rejected`:""}${s.flagged_missing?`, ${s.flagged_missing} not in the file`:""}`,!!s.rejected_rows);
      SC.for=null;await load()}
    catch(e){toast(e.message,true)}finally{imp.disabled=false}};
}

HO.on("person",()=>{SC.rows=null;SC.for=null;SC.open.clear();SC.error=""});
HO.screen("scholarships","Scholarships",'<circle cx="12" cy="9" r="6"/><path d="M8.5 14 7 22l5-3 5 3-1.5-8"/>',view,bind,"programs");
})();
