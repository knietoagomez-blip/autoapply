/* M6: "Guided setup" dialog. Eight short steps; every one can be skipped except reading the terms.
   Resume import: the PDF is read on this Mac, shown as a preview, and only the fields you tick are saved
   (into blank fields). Nothing is uploaded and the file is not kept. Opened from the Get started card (firstrun.js)
   through HO.setupGuide.open(). */
(()=>{
const STEPS=["terms","resume","details","roles","firms","apify","inbox","search"];
const TITLES={terms:"Read this first",resume:"Import from your resume",details:"Check your details",roles:"Roles, class year and sponsorship",firms:"Firms to watch",apify:"Search key",inbox:"Connect your inbox",search:"Your first search"};
const LABELS={first_name:"First name",last_name:"Last name",email:"Email",phone:"Phone",linkedin:"LinkedIn",school:"School",major:"Major",grad_month:"Graduation month",grad_year:"Graduation year",gpa:"GPA"};
const ORDER=Object.keys(LABELS);
const CLASSES=[["","Not set"],["freshman","Freshman"],["sophomore","Sophomore"],["junior","Junior"],["senior","Senior"],["graduate","Graduate"]];
let G={step:0,prefs:null,prev:null,busy:false,msg:"",who:null};
const dlg=()=>{let d=document.getElementById("guideDlg");
  if(!d){d=document.createElement("dialog");d.id="guideDlg";d.className="note wide guide";d.setAttribute("aria-labelledby","guideTitle");
    d.addEventListener("click",onClick);d.addEventListener("change",onChange);document.body.appendChild(d)}
  return d};
const today=()=>{const d=new Date();return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`};
const b64=buf=>{let s="";const a=new Uint8Array(buf);for(let i=0;i<a.length;i+=32768)s+=String.fromCharCode.apply(null,a.subarray(i,i+32768));return btoa(s)};
const basics=()=>(S.profile&&S.profile.basics)||{};
const ack=()=>!!(G.prefs&&G.prefs.terms_ack);

function body(){
  const k=STEPS[G.step],p=G.prefs||{};
  if(k==="terms")return `<p>HandsOff fills application forms in a visible browser and <b>never submits</b>. It stops at the review page and you press Submit yourself.</p>
    <p>Using LinkedIn and job sites must follow their terms. You are responsible for everything you submit.</p>
    <label class="guide-check"><input type="checkbox" id="guideAck" ${ack()||G.ackTick?"checked":""}> I have read this and I agree.</label>`;
  if(k==="resume")return resumeBody();
  if(k==="details"){const b=basics(),rows=[["first_name","First name"],["last_name","Last name"],["email","Email"],["phone","Phone"],["school","School"],["major","Major"],["grad_year","Graduation year"],["gpa","GPA"]];
    const missing=rows.filter(r=>!String(b[r[0]]||"").trim());
    return `<p>${missing.length?`${missing.length} detail${missing.length===1?" is":"s are"} still blank.`:"All the main details are filled."}</p>
      <ul class="guide-list">${rows.map(r=>`<li class="${String(b[r[0]]||"").trim()?"":"is-missing"}"><span>${esc(r[1])}</span><b>${esc(String(b[r[0]]||"Blank"))}</b></li>`).join("")}</ul>
      <button class="btn small" type="button" data-g-profile>Edit in Profile</button>`}
  if(k==="roles"){const roles=(HO.role&&HO.role.roles||[]).filter(r=>r!=="Other"),on=new Set(p.roles||[]);
    return `<p>Pick the roles you want most. Good fits show these first.</p>
      <div class="guide-roles" role="group" aria-label="Roles you want">${roles.map(r=>`<label><input type="checkbox" data-g-role="${esc(r)}" ${on.has(r)?"checked":""}> ${esc(r)}</label>`).join("")}</div>
      <label class="guide-field">Class year<select class="sel" id="guideClass">${CLASSES.map(c=>`<option value="${c[0]}" ${p.class_year===c[0]?"selected":""}>${c[1]}</option>`).join("")}</select></label>
      <fieldset class="guide-radio"><legend>Do you need visa sponsorship?</legend>
        <label><input type="radio" name="guideSpons" value="yes" ${p.needs_sponsorship===true?"checked":""}> Yes</label>
        <label><input type="radio" name="guideSpons" value="no" ${p.needs_sponsorship===false?"checked":""}> No</label>
        <label><input type="radio" name="guideSpons" value="" ${p.needs_sponsorship==null?"checked":""}> Not sure</label></fieldset>`}
  if(k==="firms")return `<p>Pick the firms you care about. HandsOff keeps notes, contacts and news for each one.</p><button class="btn small" type="button" data-g-go="firms">Open Firms</button>`;
  if(k==="apify"){const set=!!(S.profile&&S.profile.secrets&&S.profile.secrets.APIFY_TOKEN);
    return `<p>Job search uses your own Apify key. ${set?"A key is saved.":"Paste it here. It stays on this Mac."}</p>
      <label class="guide-field">Apify key<input class="field" type="password" id="guideApify" autocomplete="off" placeholder="${set?"Saved. Paste a new one to replace it":"apify_api_..."}"></label>
      <button class="btn small" type="button" data-g-apify>Save key</button>`}
  if(k==="inbox")return `<p>Optional. HandsOff can read your inbox, read only, to spot interview and assessment emails. You approve each suggestion.</p><button class="btn small" type="button" data-g-inbox>Open email settings</button>`;
  return `<p>Run your first search. New jobs land in your tracker and wait for you. Nothing is submitted.</p><button class="btn primary" type="button" data-g-search>Find jobs now</button>`;
}
function resumeBody(){
  const hasSaved=!!(S.profile&&S.profile.files&&S.profile.files.resume_path&&S.profile.files.resume_path.exists);
  let h=`<p>HandsOff reads your resume PDF on this Mac. It is not uploaded and not kept. You choose which details to save, and filled details are never replaced.</p>
    <div class="guide-pick"><label class="btn small">Choose PDF<input type="file" id="guideFile" accept="application/pdf,.pdf" hidden></label>
    ${hasSaved?`<button class="btn small" type="button" data-g-saved>Use my saved resume</button>`:""}</div>`;
  const r=G.prev;
  if(r){
    const rows=ORDER.filter(f=>r.fields[f]||r.current[f]);
    h+=`<table class="guide-table"><thead><tr><th>Save</th><th>Detail</th><th>Found</th><th>Already in profile</th></tr></thead><tbody>${rows.map(f=>{
      const cur=r.current[f],low=r.confidence[f]==="low";
      return `<tr><td><input type="checkbox" data-g-f="${f}" aria-label="Save ${esc(LABELS[f])}" ${cur||!r.fields[f]?"disabled":"checked"}></td><td>${esc(LABELS[f])}</td>
        <td><input class="field" data-g-v="${f}" value="${esc(r.fields[f])}" ${cur?"disabled":""} aria-label="${esc(LABELS[f])}">${low&&!cur?`<span class="s"> check this</span>`:""}</td><td>${esc(cur||"Blank")}</td></tr>`}).join("")}</tbody></table>`;
    if(r.experience.length){
      h+=r.experience_empty?`<p><b>Work history</b></p><ul class="guide-list">${r.experience.map((e,i)=>`<li><label><input type="checkbox" data-g-e="${i}" checked> ${esc(e.title||"Role")}, ${esc(e.company||"Company")} <span class="s">${esc([e.start,e.end||"present"].filter(Boolean).join(" to "))}</span></label></li>`).join("")}</ul>`
        :`<p class="s">Your profile already has work history, so it is left alone.</p>`}
    h+=`<button class="btn primary" type="button" data-g-apply ${G.busy?"disabled":""}>Save ticked details</button>`;
  }
  return h;
}
function draw(){
  const d=dlg(),k=STEPS[G.step],last=G.step===STEPS.length-1;
  d.innerHTML=`<h2 id="guideTitle">Guided setup (about 10 minutes)</h2>
    <p class="s" aria-live="polite">Step ${G.step+1} of ${STEPS.length}: ${esc(TITLES[k])}</p>
    <div class="guide-bar" aria-hidden="true"><span style="width:${Math.round((G.step+1)/STEPS.length*100)}%"></span></div>
    <div class="guide-body">${body()}</div>
    <p class="guide-msg s" role="status" aria-live="polite">${esc(G.msg)}</p>
    <div class="row guide-nav"><button class="btn small" type="button" data-g-back ${G.step?"":"disabled"}>Back</button>
      <button class="btn small" type="button" data-g-close>Close</button>
      <span class="grow"></span>
      ${k!=="terms"&&!last?`<button class="btn small" type="button" data-g-next>Skip</button>`:""}
      <button class="btn small primary" type="button" data-g-next="1" ${k==="terms"&&!ack()&&!G.ackTick?"disabled":""}>${last?"Done":"Next"}</button></div>`;
}
async function loadPrefs(){try{G.prefs=await api("/api/prefs");G.who=S.person}catch(e){G.prefs=G.prefs||{}}}
async function open(){
  if(!S.person)return;
  if(G.who!==S.person){G={step:0,prefs:null,prev:null,busy:false,msg:"",who:S.person}}
  if(!S.profile)try{await loadProfile()}catch(e){}
  await loadPrefs();
  if(ack()&&G.step===0)G.step=1;
  G.ackTick=ack();G.msg="";draw();
  const d=dlg();if(!d.open)d.showModal();
}
function close(){const d=dlg();d.open&&d.close();render()}
async function saveAck(){
  if(ack())return true;
  try{G.prefs=await api("/api/prefs",{terms_ack:today()});HO.termsAcked&&HO.termsAcked(G.prefs.terms_ack);return true}
  catch(e){G.msg=e.message;draw();return false}
}
async function saveRoles(){
  const d=dlg(),roles=[...d.querySelectorAll("[data-g-role]")].filter(x=>x.checked).map(x=>x.dataset.gRole);
  const sp=d.querySelector('input[name="guideSpons"]:checked'),cy=d.querySelector("#guideClass");
  const body={roles,class_year:cy?cy.value:"",needs_sponsorship:sp?(sp.value==="yes"?true:sp.value==="no"?false:null):null};
  try{G.prefs=await api("/api/prefs",body);HO.emit&&HO.emit("prefs")}catch(e){G.msg=e.message;draw();return false}
  return true;
}
async function preview(args){
  G.msg="Reading…";G.prev=null;draw();
  try{G.prev=await api("/api/profile/import-resume",args);G.msg=""}catch(e){G.msg=e.message}
  draw();
}
async function applyPreview(){
  const d=dlg(),fields={},exp=[];
  d.querySelectorAll("[data-g-f]").forEach(c=>{if(c.checked&&!c.disabled){const v=d.querySelector(`[data-g-v="${c.dataset.gF}"]`).value.trim();if(v)fields[c.dataset.gF]=v}});
  d.querySelectorAll("[data-g-e]").forEach(c=>{if(c.checked)exp.push(G.prev.experience[+c.dataset.gE])});
  if(!Object.keys(fields).length&&!exp.length){G.msg="Nothing ticked.";draw();return}
  G.busy=true;draw();
  try{const j=await api("/api/profile/import-resume/apply",{fields,experience:exp});
    S.profile=j.profile;G.prev=null;G.msg=`Saved ${j.saved.length} detail${j.saved.length===1?"":"s"}${j.experience?` and ${j.experience} job${j.experience===1?"":"s"}`:""}.`}
  catch(e){G.msg=e.message}
  G.busy=false;draw();
}
async function onChange(e){
  const f=e.target;
  if(f.id==="guideAck"){G.ackTick=f.checked;draw();dlg().querySelector("#guideAck").focus()}
  else if(f.id==="guideFile"&&f.files[0]){
    const file=f.files[0];
    if(file.size>10*1024*1024){G.msg="That resume is over 10 MB.";draw();return}
    preview({data:b64(await file.arrayBuffer())});
  }
}
async function onClick(e){
  const t=e.target.closest("button");if(!t)return;
  const d=dlg(),k=STEPS[G.step];
  if(t.hasAttribute("data-g-close"))return close();
  if(t.hasAttribute("data-g-back")){G.step=Math.max(0,G.step-1);G.msg="";return draw()}
  if(t.hasAttribute("data-g-next")){
    if(k==="terms"){if(t.dataset.gNext&&!(await saveAck()))return}
    if(k==="roles"&&t.dataset.gNext&&!(await saveRoles()))return;
    if(G.step===STEPS.length-1)return close();
    G.step++;G.msg="";return draw();
  }
  if(t.hasAttribute("data-g-saved"))return preview({});
  if(t.hasAttribute("data-g-apply"))return applyPreview();
  if(t.hasAttribute("data-g-profile")){close();return go("profile")}
  if(t.dataset.gGo){close();return go(t.dataset.gGo)}
  if(t.hasAttribute("data-g-inbox")){close();return openSettings("Email")}
  if(t.hasAttribute("data-g-search")){close();go("discover");setTimeout(()=>document.querySelector("#find")?.click(),0);return}
  if(t.hasAttribute("data-g-apify")){
    const v=d.querySelector("#guideApify").value.trim();if(!v){G.msg="Paste your key first.";return draw()}
    try{const r=await api("/api/secrets",{key:"APIFY_TOKEN",value:v});S.profile.secrets=S.profile.secrets||{};S.profile.secrets.APIFY_TOKEN=r.APIFY_TOKEN;G.msg="Key saved."}
    catch(err){G.msg=err.message}
    draw();
  }
}
HO.setupGuide={open,steps:STEPS};
})();
