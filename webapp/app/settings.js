/* Quick settings navigation: category filters and a pinned action bar for the long settings sheet. */
(()=>{
const groupFor=legend=>{
  if(legend==="Desktop alerts")return"Alerts";
  if(["Appearance","Celebrations"].includes(legend))return"Appearance";
  return"Workflow";
};
HO.on("settings-open",()=>{
  const body=document.getElementById("settingsBody");if(!body||body.querySelector(".settings-nav"))return;
  const fields=[...body.querySelectorAll("fieldset")];if(!fields.length)return;
  const groups=["All","Appearance","Workflow","Alerts"];
  const nav=document.createElement("nav");nav.className="settings-nav";nav.setAttribute("aria-label","Settings sections");
  nav.innerHTML=groups.map((g,i)=>`<button type="button" class="settings-tab${i===0?" on":""}" data-section="${g}" aria-pressed="${i===0}">${g}</button>`).join("");
  body.prepend(nav);
  fields.forEach(f=>f.dataset.section=groupFor(f.querySelector("legend")?.textContent.trim()||""));
  nav.addEventListener("click",e=>{
    const b=e.target.closest("[data-section]");if(!b)return;
    nav.querySelectorAll(".settings-tab").forEach(t=>{const on=t===b;t.classList.toggle("on",on);t.setAttribute("aria-pressed",String(on))});
    fields.forEach(f=>{f.hidden=b.dataset.section!=="All"&&f.dataset.section!==b.dataset.section});
  });
});
})();
