/* Show the running HandsOff version in the sidebar. */
(function(){
  function info(data){
    if(!data||typeof data.version!=="string"||!data.version.trim())return null;
    const version=data.version.trim();
    const channel=data.release?"beta":"dev";
    const label=!data.release&&version==="dev"?"dev":`${channel} ${version}`;
    return {label,copy:`HandsOff ${label}`};
  }
  HO.versionInfo=info;
  let value=null;
  HO.slot("side-card",()=>value?`<button class="version-card" type="button" title="Copy version" aria-label="Copy ${esc(value.label)}">
    <span class="version-label">${esc(value.label)}</span><span class="version-copy" aria-hidden="true">Copy</span></button>`:"",90);
  fetch("/api/ping").then(r=>r.ok?r.json():null).then(data=>{
    value=info(data);
    if(typeof renderSide==="function")renderSide();
  }).catch(()=>{});
  document.addEventListener("click",e=>{
    const b=e.target.closest(".version-card");if(!b||!value)return;
    if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(value.copy).catch(()=>{});
  });
})();
