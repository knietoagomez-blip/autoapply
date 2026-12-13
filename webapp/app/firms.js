/* R21: Firms. One place per firm: its applications, its programs, and your own notes (contacts, notes,
   interview dates). Slot "firm-detail" (HO.fill, ctx {firm: the selected firm key}) sits under the About block
   of the selected firm; features add cards there. Notes are saved in firm_notes.json in the profile, on this computer only. Saving works
   during a run (apply.py never touches that file). Data: GET /api/firms, POST /api/firms/annotate. */
(()=>{
const FR={list:null,for:null,loading:false,error:"",sel:null,q:"",draft:null,dirty:false,status:""};
const isDate=s=>/^\d{4}-\d{2}-\d{2}$/.test(s||"");
const pad=n=>String(n).padStart(2,"0");
const today=()=>{const d=new Date();return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`};
const https=u=>/^https:\/\//.test(u||"");
const firm=()=>(FR.list||[]).find(f=>f.key===FR.sel);
const copy=f=>({contacts:(f.contacts||[]).map(c=>({...c})),notes:f.notes||"",interviews:(f.interviews||[]).map(d=>({...d}))});
/* T10: the same letter tile / site icon as Applications (logos.js paints .flogo[data-firm]) */
const logo=(name,cls="")=>HO.logos?`<span class="flogo ${cls} c${HO.logos.colorOf(name)}" data-firm="${esc(name)}" aria-hidden="true">${esc(HO.logos.monogram(name))}</span>`:"";
/* T16: description + website from Wikipedia (firm_info.py), or the person's own text. One request per firm per page load. */
const INFO=new Map();
function info(name){
  const k=String(name||"").toLowerCase();
  if(!INFO.has(k))INFO.set(k,api("/api/firm-info?firm="+encodeURIComponent(name)).catch(e=>({firm:name,about:"",status:"error",error:e.message})));
  return INFO.get(k);
}
HO.firmInfo=info;
INFO.set=(set=>function(k,p){p.then(v=>{p.done=v});return set.call(this,k,p)})(INFO.set);

function pick(key){FR.sel=key;const f=firm();FR.draft=f?copy(f):null;FR.dirty=false;FR.status=""}
function shown(){const q=FR.q.trim().toLowerCase();return (FR.list||[]).filter(f=>!q||f.name.toLowerCase().includes(q))}
function next(f){const t=today();return (f.interviews||[]).map(d=>d.date).filter(d=>d>=t).sort()[0]||""}

function listView(){
  const rows=shown();
  return `<div class="panel firm-list"><label class="firm-search"><span class="s">Find a firm</span><input class="field" id="firmQ" value="${esc(FR.q)}" autocomplete="off" aria-controls="firmList"></label>
    <ul id="firmList" class="firm-items" role="list">${rows.map(f=>{const n=next(f);return `<li><button type="button" class="firm-item ${f.key===FR.sel?"on":""}" data-firm-key="${esc(f.key)}" aria-current="${f.key===FR.sel}">
      ${logo(f.name)}<span class="firm-itxt"><b>${esc(f.name)}</b><small>${f.apps.length} job${f.apps.length===1?"":"s"}${f.sent?`, ${f.sent} sent`:""}${f.programs.length?`, ${f.programs.length} program${f.programs.length===1?"":"s"}`:""}${f.contacts.length?`, ${f.contacts.length} contact${f.contacts.length===1?"":"s"}`:""}${n?`, interview ${esc(fmtDate(n))}`:""}</small></span></button></li>`}).join("")||'<li class="s">No firms match.</li>'}</ul></div>`;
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
      <input class="field" type="date" data-fc="${i}:follow_up" value="${esc(c.follow_up||"")}" title="Follow up on (shows on the Calendar)" aria-label="Contact ${i+1}: follow up on">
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
/* T1: with no firm picked, a summary of every firm instead of an empty panel */
function summaryView(){
  const L=FR.list||[];
  if(!L.length)return `<div class="panel firm-detail"><p class="s">Firms show up here once your tracker or Programs has rows.</p></div>`;
  const t=today(),soon=new Date(Date.now()+7*864e5),wk=`${soon.getFullYear()}-${pad(soon.getMonth()+1)}-${pad(soon.getDate())}`;
  const jobs=L.reduce((n,f)=>n+f.apps.length,0),sent=L.reduce((n,f)=>n+(f.sent||0),0),people=L.reduce((n,f)=>n+f.contacts.length,0);
  const most=[...L].filter(f=>f.apps.length).sort((a,b)=>b.apps.length-a.apps.length||a.name.localeCompare(b.name)).slice(0,5);
  const ints=L.flatMap(f=>(f.interviews||[]).filter(d=>d.date>=t).map(d=>({...d,f}))).sort((a,b)=>a.date.localeCompare(b.date));
  const fus=L.flatMap(f=>(f.contacts||[]).filter(c=>isDate(c.follow_up)&&c.follow_up<=wk).map(c=>({...c,f}))).sort((a,b)=>a.follow_up.localeCompare(b.follow_up));
  const go=f=>`<button type="button" class="firm-go" data-firm-key="${esc(f.key)}">${logo(f.name,"sm")}<b>${esc(f.name)}</b></button>`;
  const stat=(n,l)=>`<div class="firm-stat"><b>${n}</b><span>${l}</span></div>`;
  return `<div class="panel firm-detail firm-summary" aria-labelledby="firmSumTitle"><h2 id="firmSumTitle">All firms</h2>
    <div class="firm-stats">${stat(L.length,"firms")}${stat(jobs,"jobs")}${stat(sent,"sent")}${stat(people,people===1?"contact":"contacts")}</div>
    <div class="firm-sum-grid">
     <section><h3>Next interview${ints.length>1?"s":""}</h3>${ints.length?`<ul class="firm-rows" role="list">${ints.slice(0,4).map(x=>`<li>${go(x.f)}<small class="s">${esc(fmtDate(x.date))}${x.note?" · "+esc(x.note):""}</small></li>`).join("")}</ul>`:'<p class="s">No interviews coming up. Add dates on a firm and they show here and on the Calendar.</p>'}</section>
     <section><h3>Most jobs</h3>${most.length?`<ul class="firm-rows" role="list">${most.map(f=>`<li>${go(f)}<small class="s">${f.apps.length} job${f.apps.length===1?"":"s"}${f.sent?`, ${f.sent} sent`:""}</small></li>`).join("")}</ul>`:'<p class="s">No jobs yet.</p>'}</section>
     <section><h3>Follow up this week</h3>${fus.length?`<ul class="firm-rows" role="list">${fus.slice(0,5).map(c=>`<li>${go(c.f)}<small class="s">${esc(c.name||"Contact")} · ${c.follow_up<t?"was due ":""}${esc(fmtDate(c.follow_up))}</small></li>`).join("")}</ul>`:'<p class="s">Nothing due. Give a contact a follow-up date to be reminded here and on the Calendar.</p>'}</section>
    </div><p class="s">Pick a firm on the left for its jobs, programs, contacts and notes.</p></div>`;
}
/* T16: about the firm */
function aboutView(f){
  const p=INFO.get(f.name.toLowerCase()),i=p&&p.done;
  if(!i){info(f.name).then(()=>{if(S.screen==="firms"&&firm()===f&&!FR.dirty)render()});return `<section class="firm-about"><p class="s">Looking up ${esc(f.name)}…</p></section>`}
  if(FR.editAbout)return `<section class="firm-about"><label class="s" for="firmAbout">Description</label>
    <textarea class="field firm-text" id="firmAbout" rows="4" maxlength="2000">${esc(i.about||"")}</textarea>
    <div class="row"><button class="btn small primary" type="button" data-about-save>Save</button><button class="btn small" type="button" data-about-cancel>Cancel</button>${i.source==="you"&&i.wikipedia?'<button class="btn small" type="button" data-about-reset>Use Wikipedia\'s</button>':""}</div></section>`;
  const site=/^https?:\/\//.test(i.website||"")?`<a href="${esc(i.website)}" target="_blank" rel="noopener">${esc(i.website.replace(/^https?:\/\/(www\.)?/,"").replace(/\/$/,""))}</a>`:"";
  const src=i.source==="wikipedia"&&/^https:\/\//.test(i.page)?`<a href="${esc(i.page)}" target="_blank" rel="noopener">Wikipedia</a>`:i.source==="you"?"Your description":"";
  return `<section class="firm-about">${i.about?`<p class="firm-desc">${esc(i.about)}</p>`:`<p class="s">${i.status==="error"||i.status==="offline"?"Couldn't reach Wikipedia right now.":"No description found."}</p>`}
    <div class="firm-meta s">${[site,src].filter(Boolean).join(" · ")}<button class="pc-link" type="button" data-about-edit>${i.about?"Edit":"Add a description"}</button></div></section>`;
}
function detailView(){
  const f=firm();
  if(!f)return summaryView();
  return `<div class="panel firm-detail" aria-labelledby="firmTitle"><div class="firm-head">${logo(f.name,"lg")}<h2 id="firmTitle">${esc(f.name)}</h2><button class="btn small" type="button" data-firm-all>All firms</button></div>
    ${aboutView(f)}
    ${HO.fill("firm-detail",{firm:FR.sel})}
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
  document.querySelectorAll("[data-firm-key]").forEach(b=>b.onclick=()=>{if(FR.dirty&&!confirm("Leave without saving your notes?"))return;pick(b.dataset.firmKey);FR.editAbout=false;render();document.getElementById("firmTitle")?.focus()});
  const all=document.querySelector("[data-firm-all]");if(all)all.onclick=()=>{if(FR.dirty&&!confirm("Leave without saving your notes?"))return;FR.sel=null;FR.draft=null;FR.dirty=false;FR.editAbout=false;render();document.getElementById("firmSumTitle")?.focus()};
  const ab=document.querySelector(".firm-about");
  if(ab)ab.onclick=async e=>{const b=e.target.closest("button");if(!b)return;const f=firm();if(!f)return;
    if(b.dataset.aboutEdit!=null){FR.editAbout=true;render();document.getElementById("firmAbout")?.focus();return}
    if(b.dataset.aboutCancel!=null){FR.editAbout=false;render();return}
    const text=b.dataset.aboutReset!=null?"":document.getElementById("firmAbout").value;
    try{const j=await api("/api/firm-info",{firm:f.name,about:text});const p=Promise.resolve(j);INFO.set(f.name.toLowerCase(),p);await p;
      FR.editAbout=false;render();toast(text.trim()?"Description saved":"Using Wikipedia's description")}catch(err){toast(err.message,true)}};
  const st=document.getElementById("firmSumTitle");if(st)st.tabIndex=-1;
  const t=document.getElementById("firmTitle");if(t)t.tabIndex=-1;
  const root=document.querySelector(".firm-notes");if(!root)return;
  const mark=()=>{FR.dirty=true;FR.status="";const st=document.getElementById("firmStatus");if(st)st.textContent="Unsaved changes"};
  root.addEventListener("input",e=>{const el=e.target;
    if(el.dataset.fc){const [i,k]=el.dataset.fc.split(":");FR.draft.contacts[+i][k]=el.value;mark()}
    else if(el.dataset.fi){const [i,k]=el.dataset.fi.split(":");FR.draft.interviews[+i][k]=el.value;mark()}
    else if(el.id==="firmNotes"){FR.draft.notes=el.value;mark()}});
  root.addEventListener("click",e=>{const b=e.target.closest("button");if(!b)return;const d=b.dataset;
    if(d.fcAdd!=null){FR.draft.contacts.push({name:"",role:"",how:"",follow_up:""});mark();render();document.querySelector(`[data-fc="${FR.draft.contacts.length-1}:name"]`)?.focus()}
    else if(d.fcDel!=null){FR.draft.contacts.splice(+d.fcDel,1);mark();render();document.querySelector("[data-fc-add]")?.focus()}
    else if(d.fiAdd!=null){FR.draft.interviews.push({date:"",note:""});mark();render();document.querySelector(`[data-fi="${FR.draft.interviews.length-1}:date"]`)?.focus()}
    else if(d.fiDel!=null){FR.draft.interviews.splice(+d.fiDel,1);mark();render();document.querySelector("[data-fi-add]")?.focus()}
    else if(d.firmSave!=null)save()});
}
/* open Firms at one firm (the contacts badge on Applications) */
HO.openFirm=name=>{const w=String(name||"").split("|")[0].trim().toLowerCase(),f=(FR.list||[]).find(x=>x.name.toLowerCase()===w);
  if(f&&!FR.dirty){pick(f.key);FR.for=S.person}else{FR.want=w;FR.list=null;FR.for=null}go("firms")};
HO.on("person",()=>{FR.list=null;FR.for=null;FR.sel=null;FR.draft=null;FR.dirty=false;FR.error="";FR.status="";FR.editAbout=false;INFO.clear()});
let lastLoad=0;
HO.on("tracker",()=>{if(S.screen==="firms"&&!FR.dirty&&!FR.loading&&Date.now()-lastLoad>30000){lastLoad=Date.now();load()}});
const firmsAfter=HO.screens.some(s=>s.key==="scholarships")?"scholarships":"programs";
HO.screen("firms","Firms",'<path d="M3 21h18"/><path d="M5 21V7l7-4 7 4v14"/><path d="M9 21v-6h6v6"/><path d="M9 10h.01M15 10h.01"/>',view,bind,firmsAfter);
})();
