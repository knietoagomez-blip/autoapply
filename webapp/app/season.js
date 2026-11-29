/* Recruiting season rollover: preview first, then confirm the archive and settings update. */
(()=>{
const slot=()=>`<fieldset class="season-settings"><legend>Recruiting season</legend>
  <label class="season-year">Summer year <input id="seasonYear" type="number" min="2000" max="2100" value="${new Date().getFullYear()+2}"></label>
  <button class="btn small" type="button" data-season-preview>Preview season change</button>
  <p class="s" id="seasonPreview" aria-live="polite">The current tracker will be archived before a fresh tracker starts.</p>
  <button class="btn primary small" type="button" data-season-apply hidden>Start new season</button>
</fieldset>`;
HO.slot("settings",slot,80);
let plan=null,planPerson=null;
HO.on("person",()=>{plan=null;planPerson=null});
HO.on("settings-open",()=>{
  const body=document.getElementById("settingsBody");if(!body||body.dataset.seasonBound)return;
  body.dataset.seasonBound="1";
  api("/api/season").then(data=>{const field=body.querySelector("#seasonYear");if(field&&!field.dataset.changed)field.value=data.year}).catch(()=>{});
  body.addEventListener("input",e=>{if(e.target.id==="seasonYear"){e.target.dataset.changed="1";plan=null;const apply=body.querySelector("[data-season-apply]");if(apply)apply.hidden=true}});
  body.addEventListener("click",async e=>{
    const preview=e.target.closest("[data-season-preview]");
    if(preview){
      const year=Number(body.querySelector("#seasonYear")?.value),out=body.querySelector("#seasonPreview"),apply=body.querySelector("[data-season-apply]");
      preview.disabled=true;apply.hidden=true;out.textContent="Checking the tracker and search settings…";
      try{plan=await api(`/api/season?year=${encodeURIComponent(year)}`);planPerson=S.person;out.textContent=`${plan.rows} tracker rows will be archived as ${plan.archive_name}. Search settings will move from ${plan.old_year} to ${plan.year}.${plan.shared?" The firms.yaml file is shared by profiles.":""}`;apply.hidden=false}
      catch(err){plan=null;planPerson=null;out.textContent=err.message}
      finally{preview.disabled=false}
      return;
    }
    const start=e.target.closest("[data-season-apply]");if(!start||!plan||planPerson!==S.person)return;
    const message=`Archive the ${plan.old_year} tracker and start the ${plan.year} season?${plan.shared?" This also changes shared firms.yaml search settings for all profiles.":""}`;
    if(!window.confirm(message))return;
    start.disabled=true;
    try{const result=await api("/api/season",{year:plan.year,confirm_shared:plan.shared,expected_old_year:plan.old_year});outcome(body,`New season started. Archived ${result.archive_name}.`);plan=null;planPerson=null;start.hidden=true;if(typeof loadTracker==="function")await loadTracker();if(typeof render==="function")render()}
    catch(err){outcome(body,err.message)}
    finally{start.disabled=false}
  });
});
function outcome(body,text){const node=body.querySelector("#seasonPreview");if(node)node.textContent=text}
})();
