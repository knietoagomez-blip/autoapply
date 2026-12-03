/* R21: Firms. One place per firm: its applications, its programs, and your own notes (contacts, notes,
   interview dates). Notes are saved in firm_notes.json in the profile, on this computer only. Saving works
   during a run (apply.py never touches that file). Data: GET /api/firms, POST /api/firms/annotate. */
(()=>{
const FR={list:null,for:null,loading:false,error:"",sel:null,q:"",draft:null,dirty:false,status:""};
const isDate=s=>/^\d{4}-\d{2}-\d{2}$/.test(s||"");
const pad=n=>String(n).padStart(2,"0");
const today=()=>{const d=new Date();return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`};
const https=u=>/^https:\/\//.test(u||"");
const firm=()=>(FR.list||[]).find(f=>f.key===FR.sel);
const copy=f=>({contacts:(f.contacts||[]).map(c=>({...c})),notes:f.notes||"",interviews:(f.interviews||[]).map(d=>({...d}))});

function pick(key){FR.sel=key;const f=firm();FR.draft=f?copy(f):null;FR.dirty=false;FR.status=""}
function shown(){const q=FR.q.trim().toLowerCase();return (FR.list||[]).filter(f=>!q||f.name.toLowerCase().includes(q))}
function next(f){const t=today();return (f.interviews||[]).map(d=>d.date).filter(d=>d>=t).sort()[0]||""}

function listView(){
  const rows=shown();
  return `<div class="panel firm-list"><label class="firm-search"><span class="s">Find a firm</span><input class="field" id="firmQ" value="${esc(FR.q)}" autocomplete="off" aria-controls="firmList"></label>
    <ul id="firmList" class="firm-items" role="list">${rows.map(f=>{const n=next(f);return `<li><button type="button" class="firm-item ${f.key===FR.sel?"on":""}" data-firm="${esc(f.key)}" aria-current="${f.key===FR.sel}">
      <b>${esc(f.name)}</b><small>${f.apps.length} job${f.apps.length===1?"":"s"}${f.sent?`, ${f.sent} sent`:""}${f.programs.length?`, ${f.programs.length} program${f.programs.length===1?"":"s"}`:""}${f.contacts.length?`, ${f.contacts.length} contact${f.contacts.length===1?"":"s"}`:""}${n?`, interview ${esc(fmtDate(n))}`:""}</small></button></li>`}).join("")||'<li class="s">No firms match.</li>'}</ul></div>`;
}
function appsView(f){
  if(!f.apps.length)return '<p class="s">No jobs from this firm in your tracker.</p>';
  return `<ul class="firm-rows" role="list">${f.apps.map(a=>`<li><span>${https(a.url)?`<a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.title||"Job")}</a>`:esc(a.title||"Job")}<small class="s">${esc([a.desk,a.location].filter(Boolean).join(" · "))}${a.closes?` · closes ${esc(fmtDate(a.closes))}`:""}</small></span>${pill(a.status)}${a.interviewing==="yes"?'<span class="pill p-int">Interviewing</span>':""}</li>`).join("")}</ul>`;
}
function progView(f){
  if(!f.programs.length)return '<p class="s">No programs from this firm.</p>';
  return `<ul class="firm-rows" role="list">${f.programs.map(p=>`<li><span>${https(p.url)?`<a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.name)}</a>`:esc(p.name)}<small class="s">${esc(p.kind==="internship"?"Internship (manual)":p.type||"Program")}${p.deadline?` · deadline ${isDate(p.deadline)?esc(fmtDate(p.deadline)):esc(p.deadline)}`:""}</small></span><span class="pill">${esc((p.my_status||"not_started").replace(/_/g," "))}</span></li>`).join("")}</ul>`;
}
function notesView(){
  const d=FR.draft;
  return `<div class="firm-notes">
    <h3>Contacts</h3>
    <div class="firm-contacts">${d.contacts.map((c,i)=>`<div class="firm-contact">
      <input class="field" data-fc="${i}:name" value="${esc(c.name)}" placeholder="Name" aria-label="Contact ${i+1} name" autocomplete="off">
      <input class="field" data-fc="${i}:role" value="${esc(c.role)}" placeholder="Role" aria-label="Contact ${i+1} role" autocomplete="off">
      <input class="field" data-fc="${i}:how" value="${esc(c.how)}" placeholder="How you met" aria-label="Contact ${i+1}: how you met" autocomplete="off">
      <button class="btn small" type="button" data-fc-del="${i}" aria-label="Remove contact ${i+1}">Remove</button></div>`).join("")||'<p class="s">No contacts yet.</p>'}</div>
    <button class="btn small" type="button" data-fc-add>Add a contact</button>
    <h3>Interview dates</h3>
    <div class="firm-interviews">${d.interviews.map((x,i)=>`<div class="firm-interview">
      <input class="field" type="date" data-fi="${i}:date" value="${esc(x.date)}" aria-label="Interview ${i+1} date">
      <input class="field" data-fi="${i}:note" value="${esc(x.note)}" placeholder="Round, who, where" aria-label="Interview ${i+1} note" autocomplete="off">
      <button class="btn small" type="button" data-fi-del="${i}" aria-label="Remove interview ${i+1}">Remove</button></div>`).join("")||'<p class="s">No interviews yet.</p>'}</div>
    <button class="btn small" type="button" data-fi-add>Add an interview</button>
    <h3><label for="firmNotes">Notes</label></h3>
    <textarea class="field firm-text" id="firmNotes" rows="5" placeholder="What you learned, who to follow up with, anything else.">${esc(d.notes)}</textarea>
    <div class="row firm-save"><button class="btn primary" type="button" data-firm-save>Save notes</button><span class="s" id="firmStatus" aria-live="polite">${esc(FR.status||(FR.dirty?"Unsaved changes":""))}</span></div>
    <p class="s">Saved in this profile on this computer only.</p></div>`;
}
function detailView(){
  const f=firm();
  if(!f)return `<div class="panel firm-detail"><p class="s">${(FR.list||[]).length?"Pick a firm to see its jobs, programs and your notes.":"Firms show up here once your tracker or Programs has rows."}</p></div>`;
  return `<div class="panel firm-detail" aria-labelledby="firmTitle"><h2 id="firmTitle">${esc(f.name)}</h2>
    <section><h3>Applications</h3>${appsView(f)}</section>
    <section><h3>Programs</h3>${progView(f)}</section>
    ${notesView()}</div>`;
}
function view(){
  if(FR.for!==S.person&&!FR.loading)load();
  return `<div class="hero"><div><h1>Firms.</h1><p class="sub">Every firm you're tracking, with its jobs, programs and your own notes.</p></div></div>
   ${FR.error?`<div class="needs" role="alert"><div class="what"><h2>Firms can't be loaded.</h2><p>${esc(FR.error)}</p></div></div>`:""}
   ${FR.list===null?'<p class="s">Loading firms…</p>':`<div class="firm-grid">${listView()}${detailView()}</div>`}`;
}
async function load(){
  const who=S.person;FR.loading=true;
  try{const j=await api("/api/firms");if(who!==S.person)return;FR.list=j.firms;FR.error="";
    if(FR.want){const w=FR.want;FR.want=null;const f=FR.list.find(x=>x.name.toLowerCase()===w);if(f)pick(f.key)}
    if(FR.sel&&!firm())FR.sel=null;if(FR.sel&&!FR.dirty){const f=firm();FR.draft=copy(f)}}
  catch(e){if(who!==S.person)return;FR.list=[];FR.error=e.message}
  finally{FR.loading=false;FR.for=who}
  if(S.screen==="firms")render();
}
async function save(){
  const f=firm();if(!f)return;const btn=document.querySelector("[data-firm-save]");if(btn)btn.disabled=true;
  try{const j=await api("/api/firms/annotate",{firm:f.name,...FR.draft});Object.assign(f,{contacts:j.firm.contacts,notes:j.firm.notes,interviews:j.firm.interviews});
    FR.draft=copy(f);FR.dirty=false;FR.status="Saved.";render();document.querySelector("[data-firm-save]")?.focus()}
  catch(e){FR.status=e.message;render()}
}
function bind(){
  const q=document.getElementById("firmQ");if(q)q.oninput=()=>{FR.q=q.value;const pos=q.selectionStart;render();const n=document.getElementById("firmQ");if(n){n.focus();n.setSelectionRange(pos,pos)}};
  document.querySelectorAll("[data-firm]").forEach(b=>b.onclick=()=>{if(FR.dirty&&!confirm("Leave without saving your notes?"))return;pick(b.dataset.firm);render();document.getElementById("firmTitle")?.focus()});
  const t=document.getElementById("firmTitle");if(t)t.tabIndex=-1;
  const root=document.querySelector(".firm-notes");if(!root)return;
  const mark=()=>{FR.dirty=true;FR.status="";const st=document.getElementById("firmStatus");if(st)st.textContent="Unsaved changes"};
  root.addEventListener("input",e=>{const el=e.target;
    if(el.dataset.fc){const [i,k]=el.dataset.fc.split(":");FR.draft.contacts[+i][k]=el.value;mark()}
    else if(el.dataset.fi){const [i,k]=el.dataset.fi.split(":");FR.draft.interviews[+i][k]=el.value;mark()}
    else if(el.id==="firmNotes"){FR.draft.notes=el.value;mark()}});
  root.addEventListener("click",e=>{const b=e.target.closest("button");if(!b)return;const d=b.dataset;
    if(d.fcAdd!=null){FR.draft.contacts.push({name:"",role:"",how:""});mark();render();document.querySelector(`[data-fc="${FR.draft.contacts.length-1}:name"]`)?.focus()}
    else if(d.fcDel!=null){FR.draft.contacts.splice(+d.fcDel,1);mark();render();document.querySelector("[data-fc-add]")?.focus()}
    else if(d.fiAdd!=null){FR.draft.interviews.push({date:"",note:""});mark();render();document.querySelector(`[data-fi="${FR.draft.interviews.length-1}:date"]`)?.focus()}
    else if(d.fiDel!=null){FR.draft.interviews.splice(+d.fiDel,1);mark();render();document.querySelector("[data-fi-add]")?.focus()}
    else if(d.firmSave!=null)save()});
}
/* open Firms at one firm (the contacts badge on Applications) */
HO.openFirm=name=>{const w=String(name||"").split("|")[0].trim().toLowerCase(),f=(FR.list||[]).find(x=>x.name.toLowerCase()===w);
  if(f&&!FR.dirty){pick(f.key);FR.for=S.person}else{FR.want=w;FR.list=null;FR.for=null}go("firms")};
HO.on("person",()=>{FR.list=null;FR.for=null;FR.sel=null;FR.draft=null;FR.dirty=false;FR.error="";FR.status=""});
let lastLoad=0;
HO.on("tracker",()=>{if(S.screen==="firms"&&!FR.dirty&&!FR.loading&&Date.now()-lastLoad>30000){lastLoad=Date.now();load()}});
const firmsAfter=HO.screens.some(s=>s.key==="scholarships")?"scholarships":"programs";
HO.screen("firms","Firms",'<path d="M3 21h18"/><path d="M5 21V7l7-4 7 4v14"/><path d="M9 21v-6h6v6"/><path d="M9 10h.01M15 10h.01"/>',view,bind,firmsAfter);
})();
