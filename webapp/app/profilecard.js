/* Profile card (Dec 2, option A): a header with cover, avatar, name and chips above the Profile tabs, and the
   Profile tab as read-only sections with Edit links, a readiness checklist, documents and passwords.
   Saves through /api/profile/basics with every basic field (the server writes all of them), so editing one
   section never blanks another. Uploads (data-upload) and passwords (data-secret) keep index.html's handlers. */
const ProfileCard=(()=>{
  let edit=null;
  const SECTIONS=[
    ["you","About you",[["first_name","First name"],["last_name","Last name"],["linkedin_url","LinkedIn profile URL"]]],
    ["contact","Contact",[["email","Email"],["phone","Phone"],["address1","Street address"],["city","City"],["state","State"],["postal_code","ZIP or postal code"],["country","Country"]]],
    ["education","Education",[["school","School"],["school_start","School start year"],["major","Major"],["degree","Degree"],["degree_full","Full degree name"],["grad_year","Graduation year"],["gpa","GPA"]]]];
  const REQUIRED=["first_name","last_name","email"];
  const KEYS={APIFY_TOKEN:["Apify token","needed to find jobs"],WORKDAY_PASSWORD:["Workday password",""],ICIMS_PASSWORD:["iCIMS password",""],
    EMAIL_ADDRESS:["Gmail address","for email codes"],EMAIL_APP_PASSWORD:["Gmail app password","for email codes"],EMAIL_IMAP_HOST:["Email server","optional"],FIRECRAWL_API_KEY:["Firecrawl key","optional"]};
  const DOCS=[["resume","resume_path","Resume"],["transcript","transcript_path","Transcript"],["cover_letter","cover_letter_path","Cover letter"]];
  const v=k=>String(S.profile?.basics?.[k]??"").trim();
  const fresh=()=>!v("first_name")&&!v("email");
  const editing=key=>edit==="all"||edit===key||(edit===null&&fresh());
  const handle=u=>{const m=String(u).match(/linkedin\.com\/in\/([^/?#]+)/i);return m?"in/"+m[1]:String(u).replace(/^https?:\/\/(www\.)?/,"")};
  const safeUrl=u=>/^https:\/\//i.test(u)?u:"";
  const initials=()=>((v("first_name")[0]||"")+(v("last_name")[0]||"")).toUpperCase()||String(label(me())||"?")[0].toUpperCase();
  const low=s=>/^[A-Z]{2}/.test(s)?s:s[0].toLowerCase()+s.slice(1);
  const fullName=()=>[v("first_name"),v("last_name")].filter(Boolean).join(" ");

  function checklist(){
    const P=S.profile,F=P.files||{},sec=P.secrets||{};
    return [
      ["Name and email",REQUIRED.every(v),"you","Add your name and email"],
      ["Phone and address",["phone","address1","city","postal_code"].every(v),"contact","Add your phone and full address"],
      ["School, major and graduation year",["school","major","grad_year"].every(v),"education","Add your school, major and graduation year"],
      ["Resume",!!F.resume_path?.exists,"doc:resume","Upload your resume"],
      ["Apify token",!!sec.APIFY_TOKEN,"key:APIFY_TOKEN","Set your Apify token to find jobs"]];
  }

  function head(tab){
    const P=S.profile,sub=[v("major"),v("school"),v("grad_year")&&"Class of "+v("grad_year")].filter(Boolean).join(" · ");
    const place=[v("city"),v("state")].filter(Boolean).join(", "),li=v("linkedin_url"),url=safeUrl(li);
    const chips=[v("degree_full")||v("degree"),v("gpa")&&"GPA "+v("gpa"),place].filter(Boolean).map(c=>`<span class="pc-chip">${esc(c)}</span>`).join("")
      +(li?(url?`<a class="pc-chip pc-li" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(handle(li))}</a>`:`<span class="pc-chip pc-li">${esc(handle(li))}</span>`):"");
    const rules=(P.answers||[]).length+(P.text_answers||[]).length,essays=P.essayCount||0;
    const tabs=[["basics","Profile"],["rules","Question rules",rules],["essays","Essays",essays],["accounts","Accounts"],["edit","Edit file"]];
    return `<section class="panel pc-hero"><div class="pc-cover" aria-hidden="true"></div><div class="pc-id">
      <div class="pc-av" aria-hidden="true">${esc(initials())}</div>
      <div class="pc-who"><h1>${esc(fullName()||"Your profile")}</h1><p class="pc-sub">${esc(sub||"Add your school and major so forms can be filled.")}</p>
       ${chips?`<div class="pc-chips">${chips}</div>`:""}</div>
      <div class="pc-acts"><button class="btn primary" type="button" data-pc-edit="all">Edit profile</button></div></div></section>
     <nav class="pc-tabs" aria-label="Profile sections">${tabs.map(([k,l,n])=>`<button class="pc-tab ${tab===k?"on":""}" ${tab===k?'aria-current="page"':""} data-t="${k}">${l}${n?`<em>${n}</em>`:""}</button>`).join("")}</nav>`;
  }

  function section([key,title,fields]){
    if(editing(key)){
      const extra=key==="you"?`<label class="pc-check"><input type="checkbox" data-basic="accept_terms" ${S.profile.basics.accept_terms?"checked":""}> I authorize HandsOff to check agreement and certification boxes using the details I provided.</label>`:"";
      return `<section class="panel pc-sec pc-editing" data-pc-sec="${key}"><header><h2>${title}</h2></header>
        <div class="pc-form">${fields.map(([k,l])=>`<label>${l}<input class="field" data-basic="${k}" value="${esc(v(k))}" autocomplete="off" ${REQUIRED.includes(k)?"required":""}></label>`).join("")}</div>${extra}
        ${edit==="all"||(edit===null&&fresh())?"":`<div class="row pc-save"><button class="btn primary" type="submit">Save</button><button class="btn" type="button" data-pc-cancel>Cancel</button></div>`}</section>`;
    }
    const val=k=>{const x=v(k);if(k==="linkedin_url"&&x){const u=safeUrl(x);return u?`<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(handle(x))}</a>`:esc(handle(x))}
      return x?esc(x):`<button type="button" class="pc-add" data-pc-edit="${key}">+ Add ${esc(low(fields.find(f=>f[0]===k)[1]))}</button>`};
    let rows=fields;
    if(key==="you")rows=[["__name","Name"],["linkedin_url","LinkedIn"],["__terms","Agreement boxes"]];
    if(key==="contact")rows=[["email","Email"],["phone","Phone"],["address1","Street address"],["__place","City and state"],["postal_code","ZIP or postal code"],["country","Country"]];
    if(key==="education")rows=[["school","School"],["__degree","Degree"],["major","Major"],["gpa","GPA"],["__years","Years"]];
    const cell=([k,l])=>{let h;
      if(k==="__name")h=fullName()?esc(fullName()):`<button type="button" class="pc-add" data-pc-edit="you">+ Add your name</button>`;
      else if(k==="__terms")h=S.profile.basics.accept_terms?"Checked for you":"Left for you to check";
      else if(k==="__place")h=[v("city"),v("state")].filter(Boolean).map(esc).join(", ")||`<button type="button" class="pc-add" data-pc-edit="contact">+ Add city and state</button>`;
      else if(k==="__degree")h=esc(v("degree_full")||v("degree"))||`<button type="button" class="pc-add" data-pc-edit="education">+ Add degree</button>`;
      else if(k==="__years")h=[v("school_start"),v("grad_year")].some(Boolean)?`${esc(v("school_start")||"?")} to ${esc(v("grad_year")||"?")}`:`<button type="button" class="pc-add" data-pc-edit="education">+ Add years</button>`;
      else h=val(k);
      return `<div><div class="pc-lbl">${l}</div><div class="pc-val">${h}</div></div>`};
    return `<section class="panel pc-sec" data-pc-sec="${key}"><header><h2>${title}</h2><button type="button" class="pc-link" data-pc-edit="${key}" aria-label="Edit ${title.toLowerCase()}">Edit</button></header>
      <div class="pc-rows">${rows.map(cell).join("")}</div></section>`;
  }

  function view(){
    const P=S.profile,F=P.files||{},order=Object.keys(KEYS),rank=k=>{const i=order.indexOf(k);return i<0?99:i},sec=Object.entries(P.secrets||{}).sort((a,b)=>rank(a[0])-rank(b[0])),items=checklist(),done=items.filter(i=>i[1]).length,pct=Math.round(done/items.length*100);
    const all=edit==="all"||(edit===null&&fresh());
    const strength=`<section class="panel pc-str"><div class="pc-lbl">Ready to apply</div><div class="pc-big"><b>${pct}%</b><span>${done===items.length?"all set":`${items.length-done} thing${items.length-done===1?"":"s"} left`}</span></div>
      <div class="pc-bar" role="progressbar" aria-label="Profile ready" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}"><i style="width:${pct}%"></i></div>
      <ul class="pc-todo">${items.map(([l,ok,fix,todo])=>`<li class="${ok?"ok":""}"><span class="pc-ck" aria-hidden="true">${ok?"✓":""}</span><span>${ok?esc(l):esc(todo)}</span>${ok?"":`<button type="button" class="pc-link" data-pc-fix="${fix}">Fix</button>`}</li>`).join("")}</ul></section>`;
    const docs=`<section class="panel pc-sec"><header><h2>Documents</h2><span class="s">PDF, up to 20 MB</span></header>
      ${DOCS.map(([up,k,l])=>{const f=F[k]||{},has=!!f.name;return `<div class="pc-file"><span class="pc-pdf ${has?"":"empty"} ${has&&!f.exists?"bad":""}" aria-hidden="true">${has?"PDF":"+"}</span>
        <div class="pc-fn"><b>${esc(has?f.name:l)}</b><span class="${has&&!f.exists?"err":"s"}">${has?(f.exists?l:"File not found"):"Not added"}</span></div>
        <label class="pc-link">${has?"Replace":"Add"}<span class="vh"> ${l}</span><input type="file" accept="application/pdf,.pdf" data-upload="${up}" hidden></label></div>`}).join("")}
      <p class="s" id="uploadStatus" aria-live="polite"></p></section>`;
    const keys=`<section class="panel pc-sec"><header><h2>Passwords &amp; keys</h2><span class="s">on this Mac</span></header>
      ${sec.map(([k,set])=>{const [n,h]=KEYS[k]||[k,""];return `<div class="pc-key"><span class="pc-dot ${set?"ok":k==="APIFY_TOKEN"?"bad":""}" aria-hidden="true"></span><span class="pc-kn">${esc(n)}${h?`<small>${esc(h)}</small>`:""}</span><span class="s">${set?"set":"not set"}</span><button class="btn small" data-secret="${esc(k)}">${set?"Change":"Set"}</button></div>`}).join("")}
      <p class="s" style="margin:10px 0 0">Only whether each is set shows here. Values go in the keychain when this Mac has one, else secrets.env.</p></section>`;
    const save=all?`<div class="row pc-save"><button class="btn primary" type="submit">Save details</button>${fresh()?"":`<button class="btn" type="button" data-pc-cancel>Cancel</button>`}<span class="s">HandsOff won’t submit applications for you.</span></div>`:"";
    return `<div class="pc-grid"><form class="pc-col" id="basicsForm" novalidate>${SECTIONS.map(section).join("")}${save}<span id="basicsStatus" class="s" aria-live="polite"></span></form>
      <div class="pc-col">${strength}${HO.fill("profile-side")}${docs}${keys}</div></div>`;
  }

  function open(key){edit=key;S.ptab="basics";if(S.screen!=="profile")go("profile");else render();
    requestAnimationFrame(()=>{const el=document.querySelector(key==="all"?"#basicsForm [data-basic]":`[data-pc-sec="${key}"] [data-basic]`);el?.focus();el?.scrollIntoView({block:"center",behavior:"smooth"})})}

  function bind(){
    document.querySelectorAll("[data-pc-edit]").forEach(b=>b.onclick=()=>open(b.dataset.pcEdit));
    document.querySelectorAll("[data-pc-cancel]").forEach(b=>b.onclick=()=>{edit=null;render()});
    document.querySelectorAll("[data-pc-fix]").forEach(b=>b.onclick=()=>{const f=b.dataset.pcFix;
      if(f.startsWith("doc:"))document.querySelector(`[data-upload="${f.slice(4)}"]`)?.click();
      else if(f.startsWith("key:"))document.querySelector(`[data-secret="${f.slice(4)}"]`)?.click();
      else open(f)});
    const form=$("#basicsForm");if(!form)return;
    form.onsubmit=async e=>{e.preventDefault();
      const status=$("#basicsStatus");status.classList.remove("err");
      const missing=[...form.querySelectorAll("[data-basic][required]")].find(i=>!i.value.trim());
      if(missing){status.textContent="First name, last name and email are needed.";status.classList.add("err");missing.focus();return}
      const values={...S.profile.basics};form.querySelectorAll("[data-basic]").forEach(i=>values[i.dataset.basic]=i.type==="checkbox"?i.checked:i.value);
      values.accept_terms=!!values.accept_terms;
      const buttons=form.querySelectorAll('button[type="submit"]');buttons.forEach(b=>b.disabled=true);status.textContent="Saving…";
      try{S.profile=await api("/api/profile/basics",values);edit=null;render();toast("Saved on this Mac.")}
      catch(err){status.textContent=err.message;status.classList.add("err");buttons.forEach(b=>b.disabled=false)}};
  }

  HO.on("person",()=>{edit=null});
  return {head,view,bind,open,checklist};
})();
