/* R12: move personal passwords from secrets.env to the keychain. Shows the list first; one click moves them. */
(()=>{
const esc=s=>String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
HO.slot("settings",()=>`<fieldset class="secmove-settings" id="secMove"><legend>Passwords</legend>
  <p class="s" id="secMoveText" aria-live="polite">Checking where passwords are saved…</p>
  <button class="btn small" type="button" data-secmove hidden>Move my passwords to the keychain</button>
</fieldset>`,85);
let busy=false;
const show=(box,data)=>{
  const text=box.querySelector("#secMoveText"),btn=box.querySelector("[data-secmove]");
  if(!data.available){text.textContent="No keychain on this computer. Passwords stay in secrets.env, a private file in this profile.";btn.hidden=true;return}
  if(!data.keys.length){text.textContent="Personal passwords are in the keychain (or not set). Nothing is in plain text.";btn.hidden=true;return}
  text.innerHTML=`${data.keys.length} in plain text in secrets.env: <span class="secmove-keys">${data.keys.map(k=>`<code>${esc(k)}</code>`).join(" ")}</span>. Moving copies each one to the keychain, checks it, then removes its line from the file.`;
  btn.hidden=false;
};
const load=()=>{
  const box=document.getElementById("secMove");if(!box)return;
  api("/api/secrets/move").then(d=>show(box,d)).catch(e=>{box.querySelector("#secMoveText").textContent=e.message});
};
HO.on("settings-open",()=>{
  load();
  const body=document.getElementById("settingsBody");if(!body||body.dataset.secmoveBound)return;
  body.dataset.secmoveBound="1";
  body.addEventListener("click",async e=>{
    const btn=e.target.closest("[data-secmove]");if(!btn||busy)return;
    const box=document.getElementById("secMove"),text=box.querySelector("#secMoveText");
    busy=true;btn.disabled=true;text.textContent="Moving…";
    try{const r=await api("/api/secrets/move",{});
      const kept=r.kept.length?` ${r.kept.length} stayed in secrets.env: ${r.kept.join(", ")}.`:"";
      api("/api/secrets/move").then(d=>{show(box,d);text.textContent=`Moved ${r.moved.length} to the keychain.${kept}`}).catch(()=>{});
      if(typeof toast==="function")toast(`Moved ${r.moved.length} to the keychain`)}
    catch(err){text.textContent=err.message}
    finally{busy=false;btn.disabled=false}
  });
});
})();
