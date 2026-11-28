/* "What I filled": at each pause, every field the app set on this application, its value, why, and how sure it is.
   Reads /api/filled (filled_fields.json, written by generic.py). Lives in the run-pause slot of the Live run screen. */
let FILLED=null,FILLED_OPEN=null,FILLED_START=0;
const FILLED_ORDER={low:0,medium:1,high:2};
const FILLED_WORD={low:"check it",medium:"probably right",high:"from you"};
function filledSource(s){
  const [head,...r]=String(s||"default").split(":"),rest=r.join(":");
  return {profile:`Your profile: ${rest.replace(/_/g," ")}`,text_answers:`Your text answer rule ${rest}`,answers:`Your answer rule ${rest}`,
    checkbox_answers:`Your checkbox rule ${rest}`,builtin:"Built-in rule",essay:"Your saved essay",experience:`Your work history, job ${rest}`,
    date:"Your profile dates",fallback:`Standard answer: ${rest}`,upload:`Your ${rest} file`,default:"Guess"}[head]||String(s);
}
function filledRows(){
  const f=(FILLED&&FILLED.fields)||[];
  return f.map((x,i)=>({...x,i})).sort((a,b)=>(FILLED_ORDER[a.confidence]??1)-(FILLED_ORDER[b.confidence]??1)||a.i-b.i);
}
async function filledLoad(){
  try{FILLED=await api("/api/filled")}catch(e){FILLED=null}
  if(S.screen==="run")render();
}
function filledPanel({pause}){
  if(!pause||pause.kind==="linkedin"||!FILLED||!Array.isArray(FILLED.fields)||!FILLED.fields.length)return"";
  if(FILLED_START&&FILLED.at&&Date.parse(FILLED.at)<FILLED_START-5000)return"";  // left over from an earlier run
  const rows=filledRows(),low=rows.filter(r=>r.confidence==="low").length;
  const open=FILLED_OPEN===null?pause.kind==="review":FILLED_OPEN;
  const cut=v=>{v=String(v??"");return v.length>80?v.slice(0,79)+"…":v};
  return `<details class="filled panel" ${open?"open":""}><summary><span class="filled-title">What I filled (${rows.length})</span>
    ${low?`<span class="filled-flag" role="status">${low} to check</span>`:`<span class="filled-ok">Nothing looks weak</span>`}</summary>
    <p class="s filled-sub">Every box the app set on this application, and why. Fix anything wrong in the browser before you continue.</p>
    <div class="filled-table" role="table" aria-label="Fields HandsOff filled">
     <div class="filled-head" role="row"><span role="columnheader">Field</span><span role="columnheader">Value</span><span role="columnheader">Why</span><span role="columnheader">Confidence</span></div>
     ${rows.map(r=>`<div class="filled-row c-${esc(r.confidence)}" role="row">
       <span class="f-label" role="cell">${esc(String(r.label).replace(/\s*\*+\s*$/,""))}</span>
       <span class="f-value" role="cell" title="${esc(r.value)}">${esc(cut(r.value))}</span>
       <span class="f-source" role="cell">${esc(filledSource(r.source))}</span>
       <span role="cell"><span class="filled-chip ${esc(r.confidence)}">${esc(r.confidence)}: ${esc(FILLED_WORD[r.confidence]||"")}</span></span></div>`).join("")}
    </div></details>`;
}
HO.slot("run-pause",filledPanel,40);
HO.on("run-event",e=>{
  if(e.type==="start"){FILLED=null;FILLED_OPEN=null;FILLED_START=Date.now()}
  if(e.type==="pause")filledLoad();
});
document.addEventListener("toggle",e=>{if(e.target&&e.target.classList&&e.target.classList.contains("filled"))FILLED_OPEN=e.target.open},true);
