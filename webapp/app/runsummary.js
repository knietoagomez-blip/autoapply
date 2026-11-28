/* Last apply run summary, kept in this browser per person. */
(()=>{
const NOTE="submitted by hand during pause";
let started=null,finished=null,startedFor=null,active=false;
const key=name=>`lastrun_${name}`;
function read(name){
  if(!name)return null;
  try{const x=JSON.parse(localGet(key(name))||"null");
    return x&&typeof x==="object"&&x.version===1&&typeof x.counts==="object"?x:null;
  }catch(e){return null}
}
function write(name,value){try{localSet(key(name),JSON.stringify(value))}catch(e){}}
function handSubmitted(job){
  const bits=String(job||"").split("|").map(x=>x.trim().toLowerCase());
  return (S.rows||[]).some(r=>{
    if(!String(r.notes||"").toLowerCase().includes(NOTE))return false;
    const title=String(r.title||"").trim().toLowerCase(),firm=String(r.firm||"").trim().toLowerCase();
    return title&&firm&&bits.includes(title)&&bits.includes(firm);
  });
}
function summarize(run){
  const res=Array.isArray(run.results)?run.results:[];
  const hand=res.filter(x=>x.status==="submitted"&&handSubmitted(x.job)).length;
  const reviewed=res.filter(x=>x.status==="reviewed").length;
  const needsHand=res.filter(x=>["manual","retry_later","error"].includes(x.status)).length;
  const skipped=res.filter(x=>x.status==="skipped").length;
  return {version:1,at:new Date().toISOString(),counts:{reviewed,hand,atReview:reviewed+hand,needsHand,skipped,total:res.length},
    seconds:started===null?0:Math.max(0,Math.round(((finished===null?Date.now():finished)-started)/1000))};
}
function duration(seconds){
  seconds=Math.max(0,Math.floor(Number(seconds)||0));
  const m=Math.floor(seconds/60),s=seconds%60;
  return m?`${m}m ${s}s`:`${s}s`;
}
function link(label,count,filter,cls=""){
  if(!count)return `<span class="rs-count ${cls}">${count} ${esc(label)}</span>`;
  return `<button class="rs-count ${cls}" type="button" data-rs-filter="${filter}">${count} ${esc(label)}</button>`;
}
function card(){
  const x=read(S.person);if(!x)return "";
  const c=x.counts||{};
  return `<section class="panel rs-card" aria-label="Last run summary"><div class="rs-head"><div><div class="eyebrow">Last run</div><div class="rs-time">${esc(duration(x.seconds))} total</div></div><button class="rs-dismiss" type="button" data-rs-dismiss aria-label="Dismiss last run summary">Dismiss</button></div>
    <div class="rs-group"><span class="rs-label">Reached review: ${c.atReview||0}</span><div class="rs-counts">${link("at review",c.reviewed||0,"reviewed")}${link("submitted by hand",c.hand||0,"submitted")}</div></div>
    <div class="rs-counts">${link("needed a hand",c.needsHand||0,"attn","rs-attn")}${link("skipped",c.skipped||0,"skipped")}</div></section>`;
}
HO.slot("overview-side",card,35);
HO.on("run-event",e=>{
  if(!e)return;
  if(e.type==="start"){
    active=S.run?.kind!=="find";started=Date.now();finished=null;startedFor=S.person;
  }
  if(e.type==="end"&&active)finished=Date.now();
});
HO.on("run-end",run=>{
  if(!active||!run||run.kind==="find"||!startedFor||startedFor!==S.person){active=false;return}
  write(startedFor,summarize(run));active=false;render();
});
document.addEventListener("click",e=>{
  const b=e.target.closest&&e.target.closest("[data-rs-filter],[data-rs-dismiss]");if(!b)return;
  if(b.hasAttribute("data-rs-dismiss")){localSet(key(S.person),"");render();return}
  S.filter=b.dataset.rsFilter;S.q="";const q=$("#q");if(q)q.value="";go("apps");
});
})();
