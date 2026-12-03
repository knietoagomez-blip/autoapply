/* Copy profiles from a source-checkout folder into the HandsOff beta data folder.
   NOT LOADED since Dec 3 (T12, owner: hide it for now): index.html no longer has its script and css tags; add them
   back to bring the card back. migrate.py, /api/migrate and test_migrate.py are unchanged. */
(()=>{
const MG={sources:[],loaded:false,enabled:false,error:"",note:"",busy:false,custom:""};
const safe=s=>typeof esc==="function"?esc(s):String(s||"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;", "'":"&#39;"}[c]));

async function load(source=""){
  MG.loaded=false;MG.error="";
  try{
    const url="/api/migrate"+(source?"?source="+encodeURIComponent(source):"");
    const j=await api(url);MG.sources=j.sources||[];MG.enabled=!!j.enabled;MG.loaded=true;
  }catch(e){MG.error=e.message;MG.loaded=true}
  renderSide();mountWelcome();
}
function profileRow(s,p,i,j){
  const clash=p.exists, blank=p.root_layout&&!p.first_name;
  const value=clash||blank?"":(p.suggested_name||p.name);
  return `<div class="mg-person"><input type="checkbox" data-mg-pick="${i}:${j}" ${p.copied?"disabled":""} aria-label="Select ${safe(p.first_name||p.name)}"><span><b>${safe(p.first_name||p.name||"Profile")}</b><small>${Number(p.file_count||0)} files · ${Number(p.size||0).toLocaleString()} bytes${p.newer?" · Your old HandsOff folder has newer changes":p.copied?" · Copied":""}</small></span>
    <span class="mg-rename"><small>${clash?"Already exists, choose a new name":blank?"Enter a profile name":"Profile name"}</small><input data-mg-name="${i}:${j}" maxlength="31" value="${safe(value)}" placeholder="e.g. Alex" aria-label="New name for ${safe(p.first_name||p.name)}" disabled></span></div>`;
}
function sourceCard(s,i){
  return `<div class="mg-source"><div class="mg-heading"><div><div class="eyebrow">${safe(s.label)}</div><p>${s.people.length} profile${s.people.length===1?"":"s"} found</p></div><button class="btn small primary" data-mg-copy="${i}" ${MG.busy?"disabled":""}>Copy selected</button></div>
    ${s.people.map((p,j)=>profileRow(s,p,i,j)).join("")}</div>`;
}
function panel(){
  if(!MG.loaded)return `<section class="mg-card"><div class="eyebrow">Import old HandsOff data</div><p>Looking for an older folder…</p></section>`;
  if(!MG.enabled)return "";
  return `<section class="mg-card"><div class="eyebrow">Import old HandsOff data</div>
    ${MG.error?`<p class="mg-error" role="alert">${safe(MG.error)}</p>`:""}
    ${MG.note?`<p class="mg-note" role="status">${safe(MG.note)}</p>`:""}
    ${MG.sources.length?`<p>Found HandsOff data. Copy it here?</p>${MG.sources.map(sourceCard).join("")}`:!MG.error?`<p>No old folder found yet. Paste its path below to scan it.</p>`:""}
    <details class="mg-custom"><summary>Look in another folder</summary><div><input class="field mg-path" value="${safe(MG.custom)}" placeholder="Paste the old HandsOff folder path" aria-label="Old HandsOff folder path"><button class="btn small mg-scan">Scan folder</button></div></details>
    <p class="mg-foot">Copying leaves the old folder untouched. You can delete it by hand later.</p></section>`;
}
HO.slot("side-card",()=>panel(),40);
function renderSide(){if(typeof window.renderSide==="function"){window.renderSide();bindCard(document.querySelector("#sideCard")||document)}}
function mountWelcome(){
  const view=document.querySelector("#view");if(!view)return;
  const h=view.querySelector("h1");
  const welcome=!!(h&&/^Welcome to HandsOff/.test(h.textContent));
  const empty=view.querySelector(".empty-state h3");
  const noApps=!!(empty&&empty.textContent.trim()==="Your pipeline starts here");
  if((!welcome&&!noApps)||!MG.enabled)return;
  const existing=view.querySelector(".mg-welcome");
  if(existing){const html=panel();if(existing.innerHTML!==html){existing.innerHTML=html;bindCard(existing)}return}
  const card=document.createElement("div");card.className="mg-welcome";card.innerHTML=panel();
  const form=view.querySelector("#createProfile");if(form)form.before(card);else if(welcome)h.after(card);else empty.closest(".empty-state").after(card);
  bindCard(card);
}
function bindCard(root=document){
  root.querySelectorAll("[data-mg-copy]").forEach(b=>b.onclick=async()=>{
    const sourceIndex=+b.dataset.mgCopy,source=MG.sources[sourceIndex];if(!source)return;
    const people=[...root.querySelectorAll(`[data-mg-pick^="${sourceIndex}:"]:checked`)].map(box=>{
      const key=box.dataset.mgPick,p=key.split(":").map(Number),name=source.people[p[1]],input=root.querySelector(`[data-mg-name="${key}"]`);
      return {name:name.name,new_name:input?.value.trim()||""};
    });
    if(!people.length){MG.error="Select at least one profile to copy.";return refresh()}
    b.disabled=true;MG.busy=true;document.querySelectorAll("[data-mg-copy]").forEach(button=>button.disabled=true);
    try{const result=await api("/api/migrate",{source:source.source,people});MG.note=result.message||"The old folder is untouched. You can delete it by hand later.";MG.error="";await load();MG.busy=false;refresh()}
    catch(e){MG.error=e.message;MG.busy=false;refresh()}
  });
  const scan=root.querySelector(".mg-scan");if(scan)scan.onclick=async()=>{
    const field=root.querySelector(".mg-path");MG.custom=field?.value.trim()||"";
    if(!MG.custom){MG.error="Enter the path to the old HandsOff folder.";return refresh()}
    try{const j=await api("/api/migrate?source="+encodeURIComponent(MG.custom));
      const known=new Set(MG.sources.map(s=>s.source));for(const s of j.sources||[])if(!known.has(s.source))MG.sources.push(s);
      MG.error=MG.sources.length?"":"No HandsOff profiles were found in that folder.";MG.loaded=true;refresh();}
    catch(e){MG.error=e.message;refresh()}
  };
}
function refresh(){renderSide();mountWelcome();bindCard(document.querySelector("#sideCard")||document)}
document.addEventListener("change",e=>{if(e.target.matches("[data-mg-pick]")){const input=e.target.closest(".mg-card")?.querySelector(`[data-mg-name="${e.target.dataset.mgPick}"]`);if(input)input.disabled=!e.target.checked}});
const observer=new MutationObserver(()=>mountWelcome());
function watch(){const view=document.querySelector("#view");if(view)observer.observe(view,{childList:true})}
  if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",()=>{watch();load()},{once:true});else{watch();load()}
HO.on("person",()=>{if(S.person)load()});
HO.on("render",screen=>{if(screen==="profile"||screen==="overview"||screen==="apps")mountWelcome()});
})();
