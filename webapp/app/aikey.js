/* M0: Settings > Keys > "AI drafts". One box for your own Anthropic key (ANTHROPIC_API_KEY), saved through the same
   /api/secrets route as the other keys. The key is never shown again, only "set" or "not set". Later features (interview
   prep, thank-you drafts) read it on the computer; their drafts are only shown to you. */
(()=>{
const isSet=()=>!!(S.profile&&S.profile.secrets&&S.profile.secrets.ANTHROPIC_API_KEY);
function inner(){
  return `<p class="s">Uses your own Anthropic key. Drafts are only shown to you. Nothing is sent or filled by itself.</p>
    <p class="s" id="aiKeyState" role="status">${isSet()?"Key set.":"No key yet."}</p>
    <div class="row"><input class="field" id="aiKeyValue" type="password" autocomplete="off" spellcheck="false" aria-label="Anthropic API key" placeholder="${isSet()?"Paste a new key to replace it":"Paste your key"}">
    <button class="btn small" type="button" id="aiKeySave">Save</button>
    ${isSet()?'<button class="btn small" type="button" id="aiKeyRemove">Remove</button>':""}</div>`;
}
function paint(){const el=document.getElementById("aiKeyBox");if(el)el.innerHTML=inner()}
async function save(value){
  const state=document.getElementById("aiKeyState");
  try{const r=await api("/api/secrets",{key:"ANTHROPIC_API_KEY",value});
    if(S.profile&&S.profile.secrets)S.profile.secrets.ANTHROPIC_API_KEY=!!r.ANTHROPIC_API_KEY;
    paint();toast(r.ANTHROPIC_API_KEY?"AI key saved":"AI key removed");HO.emit("secrets")}
  catch(e){if(state)state.textContent=e.message}
}
HO.slot("settings",()=>`<fieldset class="aikey"><legend>AI drafts</legend><div id="aiKeyBox">${inner()}</div></fieldset>`,86);
HO.on("settings-open",()=>{
  const body=document.getElementById("settingsBody");if(!body||body.dataset.aiBound)return;body.dataset.aiBound="1";
  body.addEventListener("click",e=>{
    if(e.target.closest("#aiKeySave")){const v=document.getElementById("aiKeyValue").value.trim();if(v)save(v)}
    else if(e.target.closest("#aiKeyRemove"))save("");
  });
});
})();
