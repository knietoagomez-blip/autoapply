/* M2: "From your inbox". Outcomes HandsOff read from recruiting email: sure ones are already set (with Undo), the rest are
   suggestions you apply or dismiss. Slots: overview-side (card), row-badges ("From email"), settings (legend "Inbox reader").
   Email stays read-only; nothing is sent. A scan runs every 6 hours while this page is open and an inbox is connected. */
(()=>{
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const I={for:null,auto:[],sug:[],urls:{},can:false,auto_on:true,msg:"",busy:false,pick:{}};
const KIND={assessment:"an assessment",first_round:"a first round interview",superday:"a superday",offer:"an offer",rejected:"a rejection",received:"your application was received"};
const OUT={assessment:"Assessment",first_round:"First round",superday:"Superday",offer:"Offer",rejected:"Rejected"};
const running=()=>typeof busy==="function"?busy():false;
/* background loads redraw only a screen that shows their data, and never under an open row menu, an open dialog or a box being typed in */
let qt=null;const quiet=(...screens)=>{clearTimeout(qt);if(screens.length&&!screens.includes(S.screen))return;const a=document.activeElement;
  if((typeof menuOpen==="function"&&menuOpen())||document.querySelector("dialog[open]")||(a&&a.closest&&a.closest("#view")&&a.matches("input,textarea,select,[contenteditable]"))){qt=setTimeout(()=>quiet(...screens),400);return}render()};
async function load(){
  const who=S.person;if(!who)return;
  try{
    const [r,p]=await Promise.all([api("/api/inbox"),api("/api/prefs")]);
    if(who!==S.person)return;
    const sig=JSON.stringify([r.auto_recent,r.suggestions,r.auto_urls,p.inbox_auto]),same=I.for===who&&sig===I.sig;
    I.auto=r.auto_recent||[];I.sug=r.suggestions||[];I.urls=r.auto_urls||{};I.can=!!r.can_scan;I.auto_on=p.inbox_auto!==false;I.for=who;I.sig=sig;
    if(!same)quiet("overview","apps");
  }catch(e){/* an older server: nothing to show */}
}
const day=s=>String(s||"").slice(0,10);
function autoLi(a){
  return `<li class="ib-item" data-ib-auto="${esc(a.id)}"><div><b>${esc(a.firm)}</b>: ${esc(OUT[a.outcome]||a.outcome)}
   <span class="s">set from email on ${esc(day(a.at))}</span></div><button class="btn small" data-ib="undo" data-id="${esc(a.id)}">Undo</button></li>`;
}
function sugLi(s){
  const what=KIND[s.kind]||s.kind;
  const cands=(s.candidates||[]).filter(c=>c.url);
  const chooser=!s.url&&cands.length?`<select class="sel" data-ib-pick="${esc(s.id)}" aria-label="Which job"><option value="">Which job?</option>${cands.map(c=>`<option value="${esc(c.url)}">${esc(c.firm)}: ${esc(c.title)}</option>`).join("")}</select>`:"";
  const can=s.url||(cands.length&&I.pick[s.id]);
  const label=s.kind==="received"?"Mark as submitted":"Apply";
  return `<li class="ib-item" data-ib-sug="${esc(s.id)}"><div><b>${esc(s.firm||"A firm")}</b>: looks like ${esc(what)}
   ${s.due?`<span class="s">due ${esc(s.due)}</span>`:""}<div class="s">${esc(s.reason||"")}</div>${chooser}</div>
   <div class="ib-btns"><button class="btn small primary" data-ib="apply" data-id="${esc(s.id)}" ${can?"":"disabled"}>${label}</button>
   <button class="btn small" data-ib="dismiss" data-id="${esc(s.id)}">Dismiss</button></div></li>`;
}
function card(){
  if(!I.auto.length&&!I.sug.length)return "";
  return `<section class="panel inbox" aria-label="From your inbox"><h3>From your inbox</h3>
   <p class="sub">HandsOff only reads your email. It never sends or changes any.</p>
   ${I.msg?`<p class="s" role="status">${esc(I.msg)}</p>`:""}
   ${I.auto.length?`<h4>Set for you</h4><ul class="ib-list">${I.auto.map(autoLi).join("")}</ul>`:""}
   ${I.sug.length?`<h4>Needs your click</h4><ul class="ib-list">${I.sug.map(sugLi).join("")}</ul>`:""}</section>`;
}
HO.inbox={load,scan};
HO.slot("overview-side",()=>I.for===S.person&&S.screen==="overview"?card():"",25);
HO.slot("row-badges",({row:r})=>I.urls[r.url]?`<span class="pill inbox-b" title="Set from email on ${esc(day(I.urls[r.url]))}">From email</span>`:"",25);
const set=()=>`<fieldset class="inbox-set"><legend>Inbox reader</legend>
  <label class="sw"><input type="checkbox" id="inboxAuto" ${I.auto_on?"checked":""}> Set outcomes from email by itself (sure matches only)</label>
  <p class="s">Offers and "we received your application" emails are always only suggested. An outcome you set yourself is never changed.</p>
  <div class="row"><button class="btn small" type="button" id="inboxScan">Scan now</button><span class="s" id="inboxScanMsg" role="status"></span></div></fieldset>`;
HO.slot("settings",set,45);
async function scan(manual){
  if(I.busy)return;I.busy=true;
  const m=document.getElementById("inboxScanMsg");if(m&&manual)m.textContent="Scanning...";
  try{
    const r=await api("/api/email/scan",{days:manual?30:14});
    const o=r.outcomes||{auto:0,suggested:0};
    if(m)m.textContent=`Set ${o.auto} by itself, ${o.suggested} to check.`;
    await load();await loadTracker();quiet("overview","apps");
  }catch(e){if(m)m.textContent=e.message}
  finally{I.busy=false}
}
async function act(action,id){
  try{
    const body={id,action};if(I.pick[id])body.url=I.pick[id];
    const r=await api("/api/inbox",body);
    I.auto=r.auto_recent||[];I.sug=r.suggestions||[];I.urls=r.auto_urls||{};I.msg=action==="undo"?"Put back.":"";
    await loadTracker();
  }catch(e){I.msg=e.message;toast(e.message,true);await load()}
  typeof render==="function"&&render();
}
document.addEventListener("click",e=>{
  const b=e.target.closest&&e.target.closest("[data-ib]");
  if(b&&!b.disabled){act(b.dataset.ib,b.dataset.id);return}
  if(e.target&&e.target.id==="inboxScan")scan(true);
});
document.addEventListener("change",async e=>{
  const t=e.target;if(!t)return;
  if(t.dataset&&t.dataset.ibPick!==undefined){I.pick[t.dataset.ibPick]=t.value;typeof render==="function"&&render()}
  else if(t.id==="inboxAuto"){
    try{await api("/api/prefs",{inbox_auto:t.checked});I.auto_on=t.checked}catch(err){t.checked=I.auto_on;toast(err.message,true)}
  }
});
HO.on("person",()=>{I.for=null;I.auto=[];I.sug=[];I.urls={};I.pick={};I.msg="";load()});
HO.on("settings-open",load);
setTimeout(load,1500);
setInterval(()=>{if(I.can&&!running()&&S.person)scan(false)},6*3600*1000);
})();
