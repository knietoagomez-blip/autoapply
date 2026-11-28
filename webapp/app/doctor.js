/* Health check screen. One list of checks from GET /api/doctor, grouped, each with its fix and a link to the
   right screen. Runs once when opened. "Check keys online" is the only thing that touches the network.
   The last result is kept per person in memory (not localStorage); a red dot on the sidebar item shows when
   any check failed. No secret value ever reaches this page. */
(()=>{
const DR={res:{},loading:false,error:"",online:{}};  // res[person] = last /api/doctor reply
const GROUPS=["App","Keys","Profile","Machine"];
const ICON={ok:"OK",warn:"Fix",fail:"Fix",unknown:"?"};
const LINKS={profile:["profile","Open Profile"],settings:["settings","Open Settings"],migrate:["profile","Open Profile"]};

async function run(online){
  const who=S.person;if(!who||DR.loading)return;
  DR.loading=true;DR.error="";if(S.screen==="doctor")render();
  try{const j=await api("/api/doctor?online="+(online?1:0));DR.res[who]=j;DR.online[who]=!!online}
  catch(e){DR.error=e.message}
  finally{DR.loading=false}
  renderSide();if(S.screen==="doctor")render();
}
function summary(j){
  const s=j.summary,n=s.fix;
  if(!n)return `<b>All good.</b> Nothing to fix${s.unknown?`, ${s.unknown} thing${s.unknown===1?"":"s"} we can't tell yet`:""}.`;
  return `<b>${n} thing${n===1?"":"s"} to fix.</b>${s.fail?` ${s.fail} will stop a run.`:""}`;
}
function row(c){
  const l=LINKS[c.link];
  return `<div class="dr-row dr-${esc(c.status)}" data-check="${esc(c.id)}"><span class="dr-badge" aria-label="${esc(c.status)}">${ICON[c.status]||"?"}</span>
   <div class="dr-main"><div class="dr-title">${esc(c.title)}</div>${c.detail?`<div class="dr-detail">${esc(c.detail)}</div>`:""}
   ${c.fix&&(c.status==="warn"||c.status==="fail")?`<div class="dr-fix"><b>Fix:</b> ${esc(c.fix)}</div>`:""}</div>
   ${l&&(c.status==="warn"||c.status==="fail")?`<button class="btn dr-go" data-drgo="${esc(c.link)}">${l[1]}</button>`:""}</div>`;
}
function view(){
  const j=DR.res[S.person];
  if(!j&&!DR.loading&&!DR.error&&S.person)run(false);
  const groups=j?GROUPS.map(g=>({g,rows:j.checks.filter(c=>c.group===g)})).filter(x=>x.rows.length):[];
  return `<div class="hero"><div><h1>Health check.</h1><p class="sub">Finds setup problems before a run hits them. Nothing leaves this computer unless you press Check keys online.</p></div>
   <div class="row"><button class="btn" id="drOnline" ${DR.loading?"disabled":""}>${DR.loading?"Checking…":"Check keys online"}</button><button class="btn" id="drAgain" ${DR.loading?"disabled":""}>Run again</button></div></div>
   ${DR.error?`<div class="needs" role="alert"><div class="what"><h2>The health check didn't run.</h2><p>${esc(DR.error)}</p></div></div>`:""}
   ${j?`<div class="dr-sum" id="drSum">${summary(j)}${DR.online[S.person]?` <span class="s">Keys were checked online.</span>`:""}</div>
   ${groups.map(x=>`<div class="panel dr-group"><div class="eyebrow">${x.g}</div>${x.rows.map(row).join("")}</div>`).join("")}`
   :(DR.loading?`<p class="s dr-wait">Checking…</p>`:"")}`;
}
function bind(){
  const on=document.getElementById("drOnline"),again=document.getElementById("drAgain");
  if(on)on.onclick=()=>run(true);
  if(again)again.onclick=()=>run(false);
  document.querySelectorAll("[data-drgo]").forEach(b=>b.onclick=()=>{
    if(b.dataset.drgo==="settings")document.getElementById("settings").click();else go("profile")});
}
HO.on("person",()=>{DR.error=""});
HO.on("side",()=>{
  const j=DR.res[S.person],b=document.querySelector('#nav [data-s="doctor"]');if(!b)return;
  b.querySelector(".dr-dot")?.remove();
  if(j&&j.checks.some(c=>c.status==="fail"))b.insertAdjacentHTML("beforeend",'<span class="dr-dot" title="Something needs fixing"></span>');
});
HO.screen("doctor","Health check",'<path d="M20.8 5.6a5.2 5.2 0 0 0-7.4 0L12 7l-1.4-1.4a5.2 5.2 0 0 0-7.4 7.4l1.4 1.4L12 21.8l7.4-7.4 1.4-1.4a5.2 5.2 0 0 0 0-7.4z"/><path d="M3.5 12h4l2-3 3 6 2-3h6"/>',view,bind,"profile");
})();
