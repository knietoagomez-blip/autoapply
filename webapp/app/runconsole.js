/* Step tracker in the Live run view: a calm instrument panel for the current automation state. */
(()=>{
const steps=(R)=>{
  if(R.done)return ["Started","Working","Needs you","Finished"].map((label,i)=>({label,state:"done"}));
  if(R.pause)return [{label:"Started",state:"done"},{label:"Working",state:"done"},{label:"Needs you",state:"active"},{label:"Finished",state:""}];
  const n=R.results?.length||0;
  return [{label:"Started",state:"done"},{label:n?`${n} completed`:"Working",state:"active"},{label:"Needs you",state:""},{label:"Finished",state:""}];
};
/* R23: where the current application is. Opening, Signing in, Page 2 of 5, Review. Stays put while paused. */
const STAGE_LABEL={opening:"Opening",signing_in:"Signing in",filling:"Filling",review:"Review"};
const ORDER=["opening","signing_in","filling","review"];
function stageText(P){
  if(P.stage==="filling")return P.page?(P.total?`Page ${P.page} of ${P.total}`:`Page ${P.page}`):"Filling";
  return STAGE_LABEL[P.stage]||"";
}
function strip(R){
  const P=R.progress;if(R.done||!P||!P.stage||P.stage==="done"||R.kind==="find")return "";
  const at=ORDER.indexOf(P.stage);
  const cells=ORDER.map((k,i)=>`<li class="${i<at?"done":i===at?"active":""}"${i===at?' aria-current="step"':""}>${esc(i===at?stageText(P):STAGE_LABEL[k])}</li>`).join("");
  return `<div class="run-progress"><ol>${cells}</ol><span class="sr-only" aria-live="polite">${esc(stageText(P))}</span></div>`;
}
HO.on("run-event",e=>{
  const R=typeof S!=="undefined"&&S.run;if(!R)return;
  if(e.type==="progress")R.progress=e.progress;
  if(e.type==="job"||e.type==="start"||e.type==="end")R.progress=null;
});
function update(screen){
  document.getElementById("runConsole")?.remove();
  if(screen!=="run"||!S.run)return;
  const R=S.run,hero=document.querySelector("#view .hero");if(!hero)return;
  const state=R.done?"Run complete":R.pause?"Waiting for you":R.kind==="find"?"Searching sources":"Automation active";
  const sub=R.pause?.kind?`Paused · ${R.pause.kind.replace(/_/g," ")}`:R.job?String(R.job):`${R.results?.length||0} completed`;
  const box=document.createElement("section");box.id="runConsole";box.className="run-console panel";box.setAttribute("aria-label","Live run progress");
  box.innerHTML=`<div class="run-console-head"><div><span class="run-live"><i></i>${R.done?"COMPLETE":R.pause?"AWAITING INPUT":"LIVE"}</span><h2>${esc(state)}</h2><p>${esc(sub)}</p></div><span class="run-counter">${(R.results?.length||0).toString().padStart(2,"0")} <small>DONE</small></span></div><div class="run-steps">${steps(R).map((s,i)=>`<div class="run-step ${s.state}"><i>${s.state==="done"?"✓":String(i+1).padStart(2,"0")}</i><span>${esc(s.label)}</span></div>`).join("")}</div>${strip(R)}`;
  hero.after(box);
}
HO.on("render",update);
})();
