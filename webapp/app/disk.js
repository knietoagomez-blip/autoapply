/* Disk use: read-only sizes of the data folder and, in the Mac app, its support folders. */
(()=>{
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const size=n=>{
  if(n<1048576)return "under 1 MB";
  if(n<1073741824)return (n/1048576).toFixed(1)+" MB";
  return (n/1073741824).toFixed(1)+" GB";
};
HO.slot("settings",()=>`<fieldset class="disk-settings"><legend>Disk use</legend>
  <div id="diskBody" class="s" aria-live="polite">Checking…</div>
  <button class="btn small" type="button" data-disk-refresh>Refresh</button>
</fieldset>`,95);
async function load(body){
  const out=body.querySelector("#diskBody");if(!out)return;
  out.textContent="Checking…";
  try{
    const d=await api("/api/disk");
    out.innerHTML=`<p class="disk-total">Total: <b>${esc(size(d.total))}</b></p><ul class="disk-list">${d.items.map(i=>`<li><span>${esc(i.title)}</span><span>${esc(size(i.bytes))}</span></li>`).join("")}</ul>`;
  }catch(err){out.textContent="Disk use isn't available right now."}
}
HO.on("settings-open",()=>{
  const body=document.getElementById("settingsBody");if(!body)return;
  if(!body.dataset.diskBound){
    body.dataset.diskBound="1";
    body.addEventListener("click",e=>{if(e.target.closest("[data-disk-refresh]"))load(body)});
  }
  load(body);
});
})();
