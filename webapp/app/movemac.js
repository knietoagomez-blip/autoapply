/* R19: Settings > Move to a new Mac. Export this profile to one encrypted file (passphrase), or import one.
   Passwords in the keychain go in only when "Include passwords" is ticked. Import never overwrites a profile. */
(()=>{
HO.slot("settings",()=>`<fieldset class="movemac-settings" id="moveMac"><legend>Move to a new Mac</legend>
  <p class="s">Saves this profile (answers, tracker, files, notes) in one encrypted file. Chrome sign-ins stay behind.</p>
  <form id="moveExport" class="movemac-form">
    <label>Passphrase<input class="field" type="password" id="moveExpPass" autocomplete="new-password" minlength="8" required></label>
    <label>Same passphrase again<input class="field" type="password" id="moveExpPass2" autocomplete="new-password" minlength="8" required></label>
    <label class="movemac-check"><input type="checkbox" id="moveExpPw"> Include passwords from the keychain</label>
    <div class="row"><button class="btn small primary" type="submit">Make the file</button><span class="s" id="moveExpOut" aria-live="polite"></span></div>
  </form>
  <form id="moveImport" class="movemac-form">
    <label>Move file<input class="field" type="file" id="moveImpFile" accept=".handsoff" required></label>
    <label>Passphrase<input class="field" type="password" id="moveImpPass" autocomplete="off" required></label>
    <label>Import as (optional new name)<input class="field" id="moveImpName" autocomplete="off" placeholder="keeps the original name"></label>
    <div class="row"><button class="btn small" type="submit">Import profile</button><span class="s" id="moveImpOut" aria-live="polite"></span></div>
  </form>
</fieldset>`,88);
const b64=buf=>{let s="";const a=new Uint8Array(buf);for(let i=0;i<a.length;i+=32768)s+=String.fromCharCode.apply(null,a.subarray(i,i+32768));return btoa(s)};
HO.on("settings-open",()=>{
  const ex=document.getElementById("moveExport"),im=document.getElementById("moveImport");if(!ex||!im)return;
  ex.onsubmit=async e=>{e.preventDefault();const out=document.getElementById("moveExpOut"),p1=document.getElementById("moveExpPass"),p2=document.getElementById("moveExpPass2");
    if(p1.value!==p2.value){out.textContent="The passphrases don't match.";p2.focus();return}
    const btn=ex.querySelector("button");btn.disabled=true;out.textContent="Making the file…";
    try{const j=await api("/api/move/export",{passphrase:p1.value,include_passwords:document.getElementById("moveExpPw").checked});
      const href=`/api/move/download?file=${encodeURIComponent(j.file)}&person=${encodeURIComponent(S.person)}&token=${encodeURIComponent(TOKEN)}`;
      out.innerHTML=`Ready${j.passwords?`, with ${j.passwords} password${j.passwords===1?"":"s"}`:""}. <a class="btn small" download href="${href}" id="moveDownload">Download ${esc(j.file)}</a>`}
    catch(err){out.textContent=err.message}
    finally{btn.disabled=false;p1.value="";p2.value="";document.getElementById("moveExpPw").checked=false}};
  im.onsubmit=async e=>{e.preventDefault();const out=document.getElementById("moveImpOut"),f=document.getElementById("moveImpFile").files[0],pass=document.getElementById("moveImpPass");
    if(!f){out.textContent="Choose a .handsoff file.";return}
    if(f.size>85*1024*1024){out.textContent="The move file is too large (up to 85 MB).";return}
    const btn=im.querySelector("button");btn.disabled=true;out.textContent="Importing…";
    try{const data=b64(await f.arrayBuffer());
      const j=await api("/api/move/import",{data,passphrase:pass.value,new_name:document.getElementById("moveImpName").value.trim()});
      out.textContent=`Imported ${j.person}${j.passwords.length?` with ${j.passwords.length} password${j.passwords.length===1?"":"s"}`:""}. Pick it in the person switcher.`;
      if(typeof loadPeople==="function")loadPeople().then(()=>typeof render==="function"&&render()).catch(()=>{})}
    catch(err){out.textContent=err.message}
    finally{btn.disabled=false;pass.value=""}};
});
})();
