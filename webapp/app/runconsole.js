/* Step tracker in the Live run view: a calm instrument panel for the current automation state. */
(()=>{
const steps=(R)=>{
  if(R.done)return ["Started","Working","Needs you","Finished"].map((label,i)=>({label,state:"done"}));
  if(R.pause)return [{label:"Started",state:"done"},{label:"Working",state:"done"},{label:"Needs you",state:"active"},{label:"Finished",state:""}];
  const n=R.results?.length||0;
  return [{label:"Started",state:"done"},{label:n?`${n} completed`:"Working",state:"active"},{label:"Needs you",state:""},{label:"Finished",state:""}];
};
function update(screen){
  document.getElementById("runConsole")?.remove();
  if(screen!=="run"||!S.run)return;
  const R=S.run,hero=document.querySelector("#view .hero");if(!hero)return;
  const state=R.done?"Run complete":R.pause?"Waiting for you":R.kind==="find"?"Searching sources":"Automation active";
  const sub=R.pause?.kind?`Paused · ${R.pause.kind.replace(/_/g," ")}`:R.job?String(R.job):`${R.results?.length||0} completed`;
  const box=document.createElement("section");box.id="runConsole";box.className="run-console panel";box.setAttribute("aria-label","Live run progress");
  box.innerHTML=`<div class="run-console-head"><div><span class="run-live"><i></i>${R.done?"COMPLETE":R.pause?"AWAITING INPUT":"LIVE"}</span><h2>${esc(state)}</h2><p>${esc(sub)}</p></div><span class="run-counter">${(R.results?.length||0).toString().padStart(2,"0")} <small>DONE</small></span></div><div class="run-steps">${steps(R).map((s,i)=>`<div class="run-step ${s.state}"><i>${s.state==="done"?"✓":String(i+1).padStart(2,"0")}</i><span>${esc(s.label)}</span></div>`).join("")}</div>`;
  hero.after(box);
}
HO.on("render",update);
})();
