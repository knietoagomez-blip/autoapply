/* Report a problem: makes a redacted zip on this computer. Nothing is sent anywhere. */
(()=>{
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const person=()=>typeof S!=="undefined"?S.person||"":"";
const isMac=/Mac/i.test(navigator.platform||navigator.userAgent||"");
const FILES=[
 ["run.log","the last 2,000 lines of the run log"],
 ["debug_fields.json","the fields on the last page that needed you"],
 ["filled_fields.json","what was filled on the last job, if present"],
 ["launcher logs","start-up logs, if the app keeps them"],
 ["about.json","app version, system and Python"],
 ["profile-keys.json","which profile settings are filled (names only, no values)"],
 ["tracker-counts.json","how many jobs are in each status (no job names or links)"]];
const NEVER="Your passwords, secrets.env, accounts, browser sign-ins, resume and transcript, profile answers, tracker rows and email data are never included.";
let made=null;
const api=async(path,body)=>{
 const sep=path.includes("?")?"&":"?";
 const r=await fetch(body?path:path+sep+"person="+encodeURIComponent(person()),{method:body?"POST":"GET",headers:{"X-Token":TOKEN,"Content-Type":"application/json"},body:body?JSON.stringify({person:person(),...body}):undefined});
 const j=await r.json().catch(()=>({}));
 if(!r.ok)throw new Error(j.error||"Could not make the report.");
 return j;
};
const button=(cls)=>`<button type="button" class="btn ${cls||""} report-open">Report a problem</button>`;
HO.slot("help",()=>`<div class="panel report-panel">${typeof HowItWorks!=="undefined"?HowItWorks.icon("bug"):""}<h3>Something went wrong?</h3><p class="sub">Make a report you can send to whoever helps you. It is a zip on this computer with your personal details removed.</p>${button()}</div>`,80);
HO.slot("settings",()=>`<fieldset class="report-settings"><legend>Report a problem</legend><p class="s">Makes a zip of your logs with personal details removed. Nothing is sent.</p>${button("small")}</fieldset>`,90);

function dlg(){
 let d=document.getElementById("reportDlg");
 if(d)return d;
 d=document.createElement("dialog");d.id="reportDlg";d.className="note wide report-dlg";d.setAttribute("aria-labelledby","reportTitle");
 document.body.appendChild(d);
 d.addEventListener("click",async e=>{
  const b=e.target.closest("[data-rp]");if(!b)return;
  const a=b.dataset.rp;
  if(a==="close")return d.close();
  if(a==="make"){draw({busy:true});try{made=await api("/api/report",{});draw({})}catch(err){draw({error:err.message})}}
  if(a==="reveal"){try{const j=await api("/api/report/reveal",{file:made.file});if(!j.revealed)draw({note:"Saved at "+j.path})}catch(err){draw({error:err.message})}}
 });
 return d;
}
function mail(){
 const body="What happened:\n\nWhich job (company and title):\n\nWhat I expected:\n\nI attached the report file I downloaded from HandsOff.";
 return "mailto:?subject="+encodeURIComponent("HandsOff problem report")+"&body="+encodeURIComponent(body);
}
function draw(st){
 const d=dlg();
 const done=made&&!st.busy;
 d.innerHTML=`<h2 id="reportTitle">Report a problem</h2>
 <p class="s report-plain"><b>Nothing is sent.</b> You choose who gets this file.</p>
 <h3 class="report-h">What the report includes</h3>
 <ul class="report-list">${FILES.map(f=>`<li><code>${esc(f[0])}</code> <span class="s">${esc(f[1])}</span></li>`).join("")}</ul>
 <p class="s">Names, emails, phone numbers, addresses, your answers, passwords, home folder and web link details are replaced with <code>[redacted]</code> before the file is made. ${esc(NEVER)}</p>
 ${st.error?`<p class="report-err" role="alert">${esc(st.error)}</p>`:""}
 ${st.note?`<p class="s">${esc(st.note)}</p>`:""}
 ${done?`<div class="report-done"><p><b>Report ready.</b> <span class="s">${esc(made.file)}, ${Math.max(1,Math.round(made.size/1024))} KB</span></p>
  <p class="s">Open the zip and read it before you send it. If something personal is still there, do not send it, and tell whoever is helping you.</p>
  <div class="report-actions"><a class="btn primary" download href="/api/report/download?file=${encodeURIComponent(made.file)}&person=${encodeURIComponent(person())}&token=${encodeURIComponent(TOKEN)}">Download</a>
  ${isMac?'<button type="button" class="btn" data-rp="reveal">Show in Finder</button>':""}
  <a class="btn" href="${mail()}">Write an email</a></div>
  <p class="s">The email link only opens your mail app with a blank message. Attach the downloaded file yourself.</p></div>`:""}
 <div class="report-actions"><button type="button" class="btn ${done?"":"primary"}" data-rp="make" ${st.busy?"disabled":""}>${st.busy?"Making…":done?"Make a new report":"Make report"}</button><button type="button" class="btn" data-rp="close">Close</button></div>`;
 if(!d.open)d.showModal();
}
document.addEventListener("click",e=>{
 if(!e.target.closest(".report-open"))return;
 const s=document.getElementById("settingsDlg");if(s&&s.open)s.close();
 made=null;draw({});
});
HO.on("person",()=>{made=null});
})();
