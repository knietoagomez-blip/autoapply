/* Key check in Settings (Dec 3, T9: the Health check screen was removed; its key rows live here now).
   Settings > Keys lists the "Keys" group from GET /api/doctor (Apify token, Firecrawl key when the firms list
   needs it) with their fixes. "Check keys online" is the only thing that touches the network. doctor.py and
   /api/doctor are unchanged (firstrun.js also reads them). No secret value ever reaches this page. */
(()=>{
const DR={res:{},loading:false,error:"",online:{}};  // res[person] = last /api/doctor reply
const ICON={ok:"OK",warn:"Fix",fail:"Fix",unknown:"?"};

async function run(online){
  const who=S.person;if(!who||DR.loading)return;
  DR.loading=true;DR.error="";paint();
  try{const j=await api("/api/doctor?online="+(online?1:0));DR.res[who]=j;DR.online[who]=!!online}
  catch(e){DR.error=e.message}
  finally{DR.loading=false}
  paint();
}
function row(c){
  const bad=c.status==="warn"||c.status==="fail";
  return `<div class="dr-row dr-${esc(c.status)}" data-check="${esc(c.id)}"><span class="dr-badge" aria-label="${esc(c.status)}">${ICON[c.status]||"?"}</span>
   <div class="dr-main"><div class="dr-title">${esc(c.title)}</div>${c.detail?`<div class="dr-detail">${esc(c.detail)}</div>`:""}
   ${c.fix&&bad?`<div class="dr-fix"><b>Fix:</b> ${esc(c.fix)}</div>`:""}</div>
   ${bad?`<button class="btn small dr-go" type="button" data-drgo="profile">Open Profile</button>`:""}</div>`;
}
function inner(){
  const j=DR.res[S.person],rows=j?j.checks.filter(c=>c.group==="Keys"):[];
  return `${DR.error?`<p class="s" role="alert">The key check didn't run: ${esc(DR.error)}</p>`:""}
    ${rows.length?rows.map(row).join(""):`<p class="s">${DR.loading?"Checking…":"No keys to check."}</p>`}
    ${DR.online[S.person]&&rows.length?'<p class="s">Keys were checked online.</p>':""}
    <div class="row"><button class="btn small" type="button" id="drOnline" ${DR.loading?"disabled":""}>${DR.loading?"Checking…":"Check keys online"}</button></div>`;
}
function paint(){const el=document.getElementById("drKeys");if(el)el.innerHTML=inner()}
HO.slot("settings",()=>`<fieldset class="dr-keys"><legend>Keys</legend><p class="s">Whether your keys are set. Nothing leaves this computer unless you press Check keys online.</p><div id="drKeys">${inner()}</div></fieldset>`,85);
HO.on("settings-open",()=>{
  if(!DR.res[S.person]&&!DR.loading)run(false);
  const body=document.getElementById("settingsBody");if(!body||body.dataset.drBound)return;body.dataset.drBound="1";
  body.addEventListener("click",e=>{
    if(e.target.closest("#drOnline"))run(true);
    else if(e.target.closest("[data-drgo]")){document.getElementById("settingsDlg")?.close();go("profile")}
  });
});
HO.on("person",()=>{DR.error=""});
})();
