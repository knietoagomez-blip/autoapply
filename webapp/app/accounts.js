/* Account records contain email addresses and password-set flags only. */
window.Accounts=(()=>{
  let state=null,person=null,error="";
  async function load(){person=S.person;state=null;error="";render();try{const result=await api("/api/accounts");if(person===S.person){state=result;render()}}catch(e){error=e.message;render()}}
  function view(){
    if(error)return `<div class="panel"><p class="err">${esc(error)}</p><button id="accountsRetry" class="btn">Try again</button></div>`;
    if(!state||person!==S.person)return '<div class="panel"><p class="s">Loading accounts…</p></div>';
    const rows=(state.icims||[]).map(row=>`<div class="account-row"><div><b>${esc(row.company)}</b><small>${esc(row.email)} · ${row.override?"Company password set":"Shared iCIMS password"}</small></div><button class="btn small" data-account-edit="${esc(row.company)}">Edit</button><button class="btn small" data-account-remove="${esc(row.company)}">Remove</button></div>`).join("")||'<p class="s">No iCIMS accounts recorded yet.</p>';
    const work=(state.workday||[]).map(row=>`<div class="account-row"><div><b>${esc(row.tenant)}</b><small>${esc(row.email)}</small></div></div>`).join("")||'<p class="s">No Workday accounts recorded yet.</p>';
    return `<div class="grid2"><div class="panel"><h2>iCIMS accounts</h2><p class="s">HandsOff records each company after sign-in. Add an existing account here to use sign-in instead of account creation. A company password overrides the shared ICIMS_PASSWORD for this person.</p>${rows}<form id="accountForm" class="account-form"><label>Company<input class="field" name="company" required maxlength="120"></label><label>Email<input class="field" name="email" type="email" required autocomplete="off"></label><label>Company password (optional)<input class="field" name="password" type="password" autocomplete="new-password"></label><div class="row"><button class="btn primary" type="submit">Save account</button><button class="btn" type="button" id="accountClear">Clear company password</button></div><p class="s" id="accountStatus" aria-live="polite"></p></form></div><div class="panel"><h2>Workday accounts</h2><p class="s">These records are maintained by the Workday flow.</p>${work}</div></div>`;
  }
  function bind(){
    const retry=document.getElementById("accountsRetry");if(retry)retry.onclick=load;
    const form=document.getElementById("accountForm");if(!form)return;
    const status=document.getElementById("accountStatus");
    document.querySelectorAll("[data-account-edit]").forEach(b=>b.onclick=()=>{const row=state.icims.find(r=>r.company===b.dataset.accountEdit);form.elements.company.value=row.company;form.elements.email.value=row.email;form.elements.password.value="";form.elements.company.focus()});
    document.querySelectorAll("[data-account-remove]").forEach(b=>b.onclick=async()=>{try{state=await api("/api/accounts/delete",{company:b.dataset.accountRemove});render()}catch(e){status.textContent=e.message}});
    form.onsubmit=async e=>{e.preventDefault();const company=form.elements.company.value,email=form.elements.email.value,password=form.elements.password.value;const body={company,email};if(password)body.password=password;try{state=await api("/api/accounts",body);form.reset();render()}catch(err){status.textContent=err.message}finally{form.elements.password.value=""}};
    document.getElementById("accountClear").onclick=async()=>{const company=form.elements.company.value,email=form.elements.email.value;if(!company||!email){status.textContent="Choose a company and email first.";return}try{state=await api("/api/accounts",{company,email,password:""});form.reset();render()}catch(err){status.textContent=err.message}};
  }
  HO.on("person",()=>{state=null;person=null;if(S.ptab==="accounts")load()});
  return {load,view,bind};
})();
