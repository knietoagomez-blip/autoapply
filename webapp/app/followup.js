/* Follow-up nudges from sent dates in status_history.json. Dismissals stay in this browser per person. */
(()=>{
const DAY=86400000;
const valid=s=>{if(!/^\d{4}-\d{2}-\d{2}$/.test(s||""))return false;const t=Date.parse(s+"T00:00:00Z");return Number.isFinite(t)&&new Date(t).toISOString().slice(0,10)===s};
const today=()=>{const d=new Date();return Date.UTC(d.getFullYear(),d.getMonth(),d.getDate())};
const age=s=>Math.floor((today()-Date.parse(s+"T00:00:00Z"))/DAY);
const days=()=>{const n=parseInt(localGet("followup_days"),10);return n>=1&&n<=365?n:14};
const key=who=>"followup_dismissed_"+(who||"");
let cache={who:null,history:null},inflight=null,stale=true,request=0,refreshPending=false;
function dismissed(who){try{const d=JSON.parse(localGet(key(who))||"{}");return d&&typeof d==="object"&&!Array.isArray(d)?d:{}}catch(e){return{}}}
function eligible(){
  const who=S.person;
  if(!who||S.rowsFor!==who||cache.who!==who||!cache.history)return [];
  const sent=cache.history.jobs||{},done=dismissed(who),min=days();
  return (S.rows||[]).filter(r=>r.url&&!isInt(r)&&r.status!=="skipped"&&!done[r.url]
      &&sent[r.url]&&valid(sent[r.url].sent)&&age(sent[r.url].sent)>=min)
    .map(r=>({...r,_sent:sent[r.url].sent,_approx:!!sent[r.url].approx,_age:age(sent[r.url].sent)}))
    .sort((a,b)=>a._sent.localeCompare(b._sent)||String(a.firm||"").localeCompare(String(b.firm||"")));
}
function load(){
  if(inflight||refreshPending||!S.person)return;
  const who=S.person,seq=++request;
  inflight=HO.history().then(h=>{if(request===seq&&S.person===who)cache={who,history:h}},()=>{if(request===seq&&S.person===who)cache={who,history:null}})
    .then(()=>{if(request===seq){inflight=null;if(S.person===who){stale=false;paint(who)}}});
}
// A row menu open when the history arrives would be closed by a full render: wait for it to close first.
function paint(who){
  if(S.person!==who)return;
  if(menuOpen())return setTimeout(()=>paint(who),400);
  render();
}
function ageText(r){const a=r._approx?"about ":"";return `${a}${r._age} days ago`}
function card(){
  if(stale||cache.who!==S.person){load();return ""}
  const list=eligible(),top=list.slice(0,5);
  if(!top.length)return "";
  return `<section class="panel fucard" aria-label="Follow-up reminders"><div class="fuhead"><div class="eyebrow">Follow up?</div><span class="s">Sent at least ${days()} days ago</span></div>
    ${top.map(r=>`<div class="furow"><div class="fuinfo"><div class="t" title="${esc(r.title||"")}">${esc(r.title||"(no title)")}</div><div class="s">${esc(r.firm||"")} · ${esc(ageText(r))}</div></div>
      <div class="fuactions"><button type="button" class="btn" data-fu-dismiss="done" data-fu-url="${esc(r.url)}" data-fu-person="${esc(S.person)}">Done</button><button type="button" class="btn fuquiet" data-fu-dismiss="skip" data-fu-url="${esc(r.url)}" data-fu-person="${esc(S.person)}">Not this one</button></div></div>`).join("")}
    ${list.length>5?`<button type="button" class="link fusee" data-fu-all data-fu-person="${esc(S.person)}">See all ${list.length} sent applications</button>`:""}</section>`;
}
HO.slot("overview-side",card,45);
HO.slot("row-badges",({row:r})=>eligible().some(x=>x.url===r.url)?'<span class="pill fu-badge">Follow up</span>':"",45);
HO.slot("settings",()=>`<fieldset class="fu-settings"><legend>Follow-up nudges</legend><label for="followupDays">Remind me after <input id="followupDays" type="number" min="1" max="365" step="1" value="${days()}"> days</label><span class="s">1 to 365 days. Saved in this browser.</span></fieldset>`,55);
function refresh(){
  stale=true;cache={who:null,history:null};inflight=null;refreshPending=true;
  const seq=++request,who=S.person;
  queueMicrotask(()=>{
    if(request!==seq)return;
    refreshPending=false;
    if(S.person!==who)return;
    load();if(S.screen==="overview")render();
  });
}
HO.on("tracker",refresh);HO.on("person",refresh);
document.addEventListener("click",e=>{
  const see=e.target.closest("[data-fu-all]");
  if(see){if(see.dataset.fuPerson!==S.person)return;S.filter="submitted";go("apps");return}
  const b=e.target.closest("[data-fu-dismiss]");
  if(!b||b.dataset.fuPerson!==S.person)return;
  const who=S.person,d=dismissed(who);d[b.dataset.fuUrl]=b.dataset.fuDismiss;
  try{localSet(key(who),JSON.stringify(d))}catch(err){}
  render();
});
document.addEventListener("change",e=>{
  if(e.target.id!=="followupDays")return;
  const n=Math.max(1,Math.min(365,parseInt(e.target.value,10)||14));
  e.target.value=n;localSet("followup_days",String(n));
  if(S.screen==="overview")render();
});
})();
