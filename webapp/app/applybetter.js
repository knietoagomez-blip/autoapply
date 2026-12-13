/* M5: apply better. (1) a note at a pause when an essay was already sent to the same firm for another desk,
   (2) a "Same essay" badge on those jobs, (3) Profile cards: resume per desk and "Use your essays in Chrome",
   (4) Settings > Privacy > "Share fill counts" (off by default; counts only).
   Data: GET /api/essay-dupes, GET/POST /api/profile/resumes-by-desk, GET /api/essays/export, GET/POST /api/prefs.
   Nothing here fills a box or clicks Submit. */
(()=>{
const DEFAULT_PATTERNS={"IB":"IB|investment banking","S&T":"S&T|sales|trading","PE":"private equity|PE","AM":"asset management",
  "Research":"research","Credit":"credit","Risk":"risk","Quant":"quant","Corp Dev":"corporate development|corp dev",
  "Consulting":"consulting","SWE":"software|engineer","Other":""};
const X={dupes:null,urls:new Set(),resumes:null,draft:null,prefs:null,person:null,err:"",busy:false};
const when=s=>{const d=new Date(String(s||"")+"T12:00:00");return isNaN(d)?"":d.toLocaleDateString(undefined,{month:"short",day:"numeric"})};
/* background loads redraw only a screen that shows their data, and never under an open row menu, an open dialog or a box being typed in */
let qt=null;const quiet=(...screens)=>{clearTimeout(qt);if(screens.length&&!screens.includes(S.screen))return;const a=document.activeElement;
  if((typeof menuOpen==="function"&&menuOpen())||document.querySelector("dialog[open]")||(a&&a.closest&&a.closest("#view")&&a.matches("input,textarea,select,[contenteditable]"))){qt=setTimeout(()=>quiet(...screens),400);return}render()};

async function loadUrls(){
  const was=JSON.stringify([[...X.urls],X.dupes||[]]);
  try{const j=await api("/api/essay-dupes");X.urls=new Set(j.urls||[]);X.dupes=j.warnings||[]}catch(e){X.urls=new Set();X.dupes=[]}
  if(JSON.stringify([[...X.urls],X.dupes])!==was)quiet("apps","overview","run");
}
async function loadResumes(){
  X.person=S.person;X.err="";
  try{const j=await api("/api/profile/resumes-by-desk");if(X.person!==S.person)return;X.resumes=j;X.draft=j.rows.map(r=>({...r}))}
  catch(e){X.err=e.message;X.resumes=null}
  quiet("profile");
}
async function loadPrefs(){try{X.prefs=await api("/api/prefs")}catch(e){X.prefs=null}paintFill()}

/* ---- pause banner ---- */
HO.slot("run-pause",()=>{
  const w=X.dupes||[];
  if(!w.length)return"";
  return `<div class="ab-warn panel" role="status">${w.map(x=>`<p><b>This essay also went to ${esc(x.desk||x.title||"another job")} at ${esc(x.firm_label)}${x.at?` on ${esc(when(x.at))}`:""}.</b> Check it fits.${x.label?` <small class="s">(${esc(x.label)})</small>`:""}</p>`).join("")}</div>`;
},32);
HO.on("run-event",e=>{if(e.type==="pause")loadUrls();if(e.type==="start")X.dupes=null});

/* ---- badge ---- */
HO.slot("row-badges",({row:r})=>X.urls.has(r.url)?`<span class="pill ab-same" title="You sent the same essay to this firm for another job">Same essay</span>`:"",40);

/* ---- Profile cards ---- */
function resumeCard(){
  if(X.err)return `<section class="panel pc-sec ab-card"><header><h2>Resume per desk</h2></header><p class="err">${esc(X.err)}</p></section>`;
  if(!X.resumes||X.person!==S.person){if(X.person!==S.person)setTimeout(loadResumes);return""}
  const files=X.resumes.files||[],rows=X.draft;
  const sel=(r,i)=>`<select class="sel" data-ab-file="${i}" aria-label="Resume file for row ${i+1}"><option value="">Choose a file</option>${
    [...new Set([...files,...(r.file&&!files.includes(r.file)?[r.file]:[])])].map(f=>`<option ${f===r.file?"selected":""}>${esc(f)}</option>`).join("")}</select>`;
  return `<section class="panel pc-sec ab-card" id="abResumes"><header><h2>Resume per desk</h2></header>
    <p class="s">A different resume for each kind of job. The first pattern that matches the desk, then the title, then the posting words picks the file. Otherwise your normal resume is used.</p>
    ${files.length?"":`<p class="s">Put resume files (PDF or Word) in your HandsOff folder to pick them here.</p>`}
    ${rows.map((r,i)=>`<div class="row ab-row"><input class="field" data-ab-match="${i}" value="${esc(r.match)}" aria-label="Pattern for row ${i+1}" placeholder="e.g. IB|investment banking">${sel(r,i)}<button class="btn small" type="button" data-ab-del="${i}" aria-label="Remove row ${i+1}">Remove</button></div>`).join("")}
    <div class="row"><select class="sel" id="abAdd" aria-label="Add a role"><option value="">Add a role...</option>${Object.keys(DEFAULT_PATTERNS).map(k=>`<option>${esc(k)}</option>`).join("")}</select>
    <button class="btn small primary" type="button" id="abSave">Save</button></div></section>`;
}
function essaysCard(){
  const href=`/api/essays/export?person=${encodeURIComponent(S.person||"")}&token=${encodeURIComponent(TOKEN)}`;
  return `<section class="panel pc-sec ab-card"><header><h2>Use your essays in Chrome</h2></header>
    <p class="s">Download your saved essays as a file, then import it in the HandsOff Chrome extension. The file stays on your computer.</p>
    <div class="row"><a class="btn small" id="abExport" download href="${href}">Download essays file</a></div></section>`;
}
HO.slot("profile-side",()=>resumeCard()+essaysCard(),60);
HO.on("person",()=>{X.resumes=null;X.draft=null;X.urls=new Set();X.dupes=null;loadUrls();loadPrefs()});
HO.on("tracker",()=>{if(X.dupes===null)loadUrls()});

document.addEventListener("input",e=>{
  const t=e.target;if(!t||!X.draft)return;
  if(t.dataset&&t.dataset.abMatch!==undefined)X.draft[+t.dataset.abMatch].match=t.value;
});
document.addEventListener("change",async e=>{
  const t=e.target;if(!t)return;
  if(t.dataset&&t.dataset.abFile!==undefined&&X.draft){X.draft[+t.dataset.abFile].file=t.value;return}
  if(t.id==="abAdd"&&t.value&&X.draft){X.draft.push({match:DEFAULT_PATTERNS[t.value]||"",file:""});render();return}
  if(t.id==="fillStatsOn"){
    try{X.prefs=await api("/api/prefs",{fill_stats:t.checked});toast(t.checked?"Fill counts on":"Fill counts off")}
    catch(x){t.checked=!t.checked;toast(x.message,true)}
  }
});
document.addEventListener("click",async e=>{
  const del=e.target.closest&&e.target.closest("[data-ab-del]");
  if(del&&X.draft){X.draft.splice(+del.dataset.abDel,1);render();return}
  if(e.target.closest&&e.target.closest("#abSave")&&X.resumes){
    try{
      const j=await api("/api/profile/resumes-by-desk",{base:X.resumes.base,rows:X.draft.filter(r=>r.match.trim()||r.file)});
      X.resumes=j;X.draft=j.rows.map(r=>({...r}));toast("Resume rules saved");render();
    }catch(x){toast(x.message,true)}
  }
});

/* ---- Settings > Privacy ---- */
const fillHtml=()=>`<p class="s">Counts only: job system, step reached, how many fields were filled or left blank. Never what you typed, never which jobs.</p>
  <label class="row"><input type="checkbox" id="fillStatsOn" ${X.prefs&&X.prefs.fill_stats?"checked":""} ${X.prefs?"":"disabled"}><span>Share fill counts</span></label>
  <p class="s">Off unless you turn it on.</p>`;
function paintFill(){const el=document.getElementById("fillStatsBox");if(el)el.innerHTML=fillHtml()}
HO.slot("settings",()=>`<fieldset class="fillstats"><legend>Share fill counts</legend><div id="fillStatsBox">${fillHtml()}</div></fieldset>`,88);
HO.on("settings-open",loadPrefs);
if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",()=>setTimeout(()=>{loadUrls();loadPrefs()}));
else setTimeout(()=>{loadUrls();loadPrefs()});
})();
