/* R20: "Fill first, review after". A per-browser switch beside the apply buttons (aa_queue) that makes apply runs
   fill up to QUEUE_SIZE applications first and review them one after another, and a "Queued" list at the pause.
   Never touches Submit: the run still stops at every review page. */
(()=>{
const QUEUE_SIZE=5;
let QUEUE=null;
const on=()=>localGet("queue")==="1";
function switchHtml(){
  const busy=typeof running==="function"&&running();
  return `<label class="queue-switch" title="Fills up to ${QUEUE_SIZE} applications, then you review them one after another. HandsOff never clicks Submit.">
    <input type="checkbox" id="queueOn" ${on()?"checked":""} ${busy?"disabled":""}><span>Fill first, review after</span>
    <small class="queue-hint">Fills up to ${QUEUE_SIZE} applications, then you review them one after another. HandsOff never clicks Submit.</small></label>`;
}
HO.slot("apps-actions",switchHtml,45);
document.addEventListener("change",e=>{
  if(!e.target||e.target.id!=="queueOn")return;
  if(e.target.checked)localSet("queue","1");else{try{localStorage.removeItem("aa_queue")}catch(x){}}
  render();
});
/* This file loads before index.html's own script, so begin() does not exist yet: wrap it once the page is parsed. */
function wrapBegin(){
  const orig=window.begin;if(typeof orig!=="function"||orig.queueWrapped)return;
  const w=(path,body)=>orig(path,path==="/api/apply"&&on()&&!(body&&body.urls)?{...body,queue:QUEUE_SIZE}:body);
  w.queueWrapped=true;window.begin=w;
}
if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",wrapBegin);else wrapBegin();
async function load(){
  try{QUEUE=await api("/api/queue")}catch(e){QUEUE=null}
  if(S.screen==="run")render();
}
function list(){
  const items=(QUEUE&&Array.isArray(QUEUE.items))?QUEUE.items:[];
  if(!items.length)return"";
  const label={queued:"waiting",reviewing:"reviewing now",done:"done"};
  return `<div class="queue-list panel" aria-label="Review queue"><b>Queued:</b> ${items.map(i=>
    `<span class="queue-item ${esc(i.state)}" title="${esc(i.title)}">${esc(i.firm||i.title||"Job "+i.n)}${label[i.state]?` <small>(${esc(label[i.state])})</small>`:""}</span>`).join(", ")}</div>`;
}
HO.slot("run-pause",()=>list(),35);
HO.on("run-event",e=>{
  if(e.type==="start")QUEUE=null;
  if(e.type==="pause"||(e.type==="progress"&&e.progress&&(e.progress.stage==="queue"||e.progress.stage==="review")))load();
});
})();
