/* R5: a short, per-profile checklist for getting started. */
(()=>{
let doctorApify=false,doctorFor=null,profileSig="",termsAck=null,prefsFor=null,openFor=null;  // termsAck: null = not loaded, "" = not accepted (M6); openFor: whose list is expanded, so a redraw keeps it open
const hidden=()=>!!S.person&&localGet(`firstrun_hidden_${S.person}`)==="1";
const steps=()=>{
  const p=S.profile||{},b=p.basics||{},f=p.files||{};
  const trackerReady=S.rowsFor===S.person&&(S.rows||[]).length>0;
  return [
    {key:"details",label:"Add your details",done:[b.first_name,b.last_name,b.email].every(v=>String(v||"").trim()),screen:"profile",action:"Open Profile"},
    {key:"resume",label:"Add your resume",done:!!f.resume_path?.exists,screen:"profile",action:"Open Profile"},
    {key:"apify",label:"Set your Apify key",done:doctorApify,screen:"profile",action:"Open Profile"},
    {key:"search",label:"Find your first jobs",done:trackerReady,screen:"discover",action:"Find jobs"}
  ];
};
function next(){return steps().find(s=>!s.done)||{key:"search",label:"Find your first jobs",screen:"discover",action:"Find jobs"}}
function card(){
  const list=steps(),done=list.filter(s=>s.done).length;
  if(!S.person||done===4||hidden())return "";
  return `<section class="firstrun-card" aria-labelledby="firstrun-title">
    <div class="firstrun-head"><button type="button" class="firstrun-toggle" data-fr-toggle aria-expanded="${openFor===S.person}" aria-controls="firstrun-body"><span><h3 id="firstrun-title">Get started</h3><p>${done} of 4 steps done</p></span><span class="firstrun-chevron" aria-hidden="true">⌄</span></button><button type="button" class="firstrun-dismiss" data-fr-dismiss aria-label="Dismiss getting started checklist" title="Dismiss">×</button></div>
    <div id="firstrun-body" class="firstrun-body" ${openFor===S.person?"":"hidden"}><ol>${list.map(s=>`<li class="${s.done?"is-done":""}"><span class="firstrun-mark" aria-hidden="true">${s.done?"✓":""}</span><span>${esc(s.label)}</span></li>`).join("")}</ol>
    ${termsAck===""?`<button class="firstrun-guide" type="button" data-fr-guide>Start guided setup</button>`:""}
    <button class="firstrun-next" type="button" data-fr-next="${next().screen}">${esc(next().action)} ${ic("arrow","width:14px;height:14px")}</button></div>
  </section>`;
}
function nextStep(){
  const s=next();
  if(s.key==="search")return {title:"Find your first jobs",text:"Run a search to add jobs to your tracker.",screen:"discover",action:"Go to Discover jobs"};
  if(s.key==="resume")return {title:"Add your resume",text:"Choose the resume used for applications.",screen:"profile",action:"Open Profile"};
  if(s.key==="apify")return {title:"Set your Apify key",text:"Add the key in Profile so HandsOff can search LinkedIn.",screen:"profile",action:"Open Profile"};
  return {title:"Add your details",text:"Fill in your first name, last name and email.",screen:"profile",action:"Open Profile"};
}
function empty(where){
  const s=nextStep();
  if(where==="apps"&&((S.rows||[]).length||S.rowsFor!==S.person))return "";
  if(where==="discover"&&((S.rows||[]).some(r=>r.status==="new")||S.rowsFor!==S.person))return "";
  if(where==="run"&&S.run)return "";
  return `<section class="firstrun-empty" aria-label="Next step"><div><h3>${esc(s.title)}</h3><p>${esc(s.text)}</p></div><button class="btn small primary" type="button" data-fr-next="${s.screen}">${esc(s.action)} ${ic("arrow","width:14px;height:14px")}</button></section>`;
}
HO.stepsForFirstRun=steps;
HO.slot("side-card",card,50);
HO.slot("apps-above-table",()=>empty("apps"),5);
HO.slot("discover-empty",()=>empty("discover"),5);
HO.slot("run-empty",()=>empty("run"),5);
function signature(){return JSON.stringify([S.profile?.basics,S.profile?.files,S.profile?.secrets])}
function loadDoctor(force=false){
  if(!S.person)return;
  const who=S.person,sig=signature();
  if(!force&&doctorFor===who&&sig===profileSig)return;
  doctorFor=who;profileSig=sig;doctorApify=false;
  api("/api/doctor").then(j=>{
    if(S.person!==who)return;
    doctorApify=(j.checks||[]).some(c=>c.id==="keys.apify"&&c.status==="ok");
    renderSide();
  }).catch(()=>{if(S.person===who){doctorApify=false;renderSide()}});
}
function loadPrefs(){
  if(!S.person)return;
  const who=S.person;prefsFor=who;termsAck=null;
  api("/api/prefs").then(j=>{if(S.person===who){termsAck=j.terms_ack||"";renderSide()}}).catch(()=>{if(S.person===who)termsAck=null});
}
HO.termsAcked=v=>{termsAck=v||"";renderSide()};
function mount(){
  document.querySelectorAll("aside > .firstrun-card").forEach(card=>card.remove());
  const card=document.querySelector("#sideCard .firstrun-card"),cheer=document.getElementById("cheer");
  if(card&&cheer)cheer.after(card);
}
HO.on("person",()=>{loadDoctor(true);loadPrefs()});
HO.on("render",()=>{if(S.person&&prefsFor!==S.person)loadPrefs()});
HO.on("render",()=>loadDoctor(false));
HO.on("tracker",()=>renderSide());
HO.on("side",mount);
document.addEventListener("click",e=>{
  if(e.target.closest("[data-fr-dismiss]")){localSet(`firstrun_hidden_${S.person}`,"1");renderSide();return}
  const toggle=e.target.closest("[data-fr-toggle]");if(toggle){const body=document.getElementById("firstrun-body"),open=body.hidden;body.hidden=!open;openFor=open?S.person:null;toggle.setAttribute("aria-expanded",String(open));return}
  if(e.target.closest("[data-fr-guide]")){HO.setupGuide&&HO.setupGuide.open();return}
  const b=e.target.closest("[data-fr-next]");if(b){go(b.dataset.frNext);return}
  if(e.target.closest("[data-fr-find]"))document.querySelector("#find")?.click();
});
})();
