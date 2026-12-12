/* M4: Interview prep for one firm, "Why this firm" drafts and thank-you note drafts.
   Slot "firm-detail" (Firms screen): an "Interview prep" button opens #prepDlg (full height, printable).
   Slot "overview-side": a "Thank-you notes" card for interviews from the last 14 days.
   Data: GET /api/prep?firm=, POST /api/prep/why, POST /api/prep/why/save-essay, GET/POST /api/thankyou.
   Drafts are only shown in an editable box. HandsOff never sends, fills or saves them by itself (Save as essay is a click).
   Technicals checkboxes stay in this browser (localStorage aa_prep_<firm>). */
(()=>{
const P={key:"",data:null,error:"",desk:"",msg:"",busy:false,text:"",id:""};
const T={for:null,data:null,loading:false,msg:"",busy:false};
const sk=()=>"aa_prep_"+P.key;
const checked=()=>{try{const a=JSON.parse(localStorage.getItem(sk())||"[]");return new Set(Array.isArray(a)?a:[])}catch(e){return new Set()}};
const setChecked=s=>{try{localStorage.setItem(sk(),JSON.stringify([...s]))}catch(e){}};
const https=u=>/^https:\/\//.test(u||"");
const link=(u,t)=>https(u)?`<a href="${esc(u)}" target="_blank" rel="noopener">${esc(t)}</a>`:esc(t);
const dlg=()=>{
  let d=document.getElementById("prepDlg");
  if(d)return d;
  d=document.createElement("dialog");d.id="prepDlg";d.className="note prep-dialog";d.setAttribute("aria-labelledby","prepTitle");
  document.body.appendChild(d);
  d.addEventListener("click",onClick);
  d.addEventListener("change",onChange);
  d.addEventListener("input",e=>{if(e.target.id==="prepWhyText")P.text=e.target.value});
  return d;
};
function section(h,body){return `<section class="prep-sec"><h3>${h}</h3>${body}</section>`}
function view(){
  const d=P.data;
  if(P.error)return `<div class="prep-head"><h2 id="prepTitle">Interview prep</h2><button class="btn small" type="button" data-prep-close>Close</button></div><p class="s" role="alert">${esc(P.error)}</p>`;
  if(!d)return `<div class="prep-head"><h2 id="prepTitle">Interview prep</h2><button class="btn small" type="button" data-prep-close>Close</button></div><p class="s">Loading…</p>`;
  const done=checked();
  const about=d.about.text?`<p class="firm-desc">${esc(d.about.text)}</p><p class="s">${[https(d.about.website)?link(d.about.website,d.about.website.replace(/^https?:\/\/(www\.)?/,"").replace(/\/$/,"")):"",d.about.source==="wikipedia"?link(d.about.page,"Wikipedia"):d.about.source==="you"?"Your description":""].filter(Boolean).join(" · ")}</p>`
    :`<p class="s">${d.about.status==="offline"?"Couldn't reach Wikipedia right now.":"No description found. You can add one on the Firms screen."}</p>`;
  const news=d.news.items.length?`<ul class="prep-list">${d.news.items.map(n=>`<li>${link(n.url,n.title)}<small class="s"> ${esc([n.source,n.date&&fmtDate(n.date)].filter(Boolean).join(" · "))}</small></li>`).join("")}</ul>`
    :`<p class="s">${d.news.status==="offline"?"News isn't available right now.":"No recent headlines found."}</p>`;
  const jobs=d.jobs.length?`<ul class="prep-list">${d.jobs.map(j=>`<li>${link(j.url,j.title||"Job")} <span class="pill">${esc(j.role)}</span><small class="s"> ${esc([j.desk,j.location].filter(Boolean).join(" · "))}</small></li>`).join("")}</ul>`:'<p class="s">No jobs from this firm in your tracker.</p>';
  const tech=Object.entries(d.technicals).map(([role,items])=>`<h4>${esc(role)}</h4>${items.length?`<ul class="prep-checks">${items.map(t=>{const id=role+"|"+t.topic;return `<li><label><input type="checkbox" data-prep-check="${esc(id)}" ${done.has(id)?"checked":""}> <b>${esc(t.topic)}</b> <span class="s">${esc(t.why)}</span></label></li>`}).join("")}</ul>`:'<p class="s">No topics for this role yet.</p>'}`).join("");
  const beh=d.behavioral.length?`<ul class="prep-checks">${d.behavioral.map(b=>{const id="behavioral|"+b;return `<li><label><input type="checkbox" data-prep-check="${esc(id)}" ${done.has(id)?"checked":""}> ${esc(b)}</label></li>`}).join("")}</ul>`:"";
  const people=d.contacts.length?`<ul class="prep-list">${d.contacts.map(c=>`<li><b>${esc(c.name||"Contact")}</b> <small class="s">${esc([c.role,c.how].filter(Boolean).join(" · "))}</small></li>`).join("")}</ul>`:'<p class="s">No contacts saved.</p>';
  const ints=d.interviews.length?`<ul class="prep-list">${d.interviews.map(i=>`<li>${esc(fmtDate(i.date))}${i.note?` <small class="s">${esc(i.note)}</small>`:""}</li>`).join("")}</ul>`:"";
  const ass=d.assessments.length?`<ul class="prep-list">${d.assessments.map(a=>`<li>${esc(a.vendor||"Assessment")} · due ${esc(fmtDate(a.due))}${a.done?" (done)":""}</li>`).join("")}</ul>`:'<p class="s">No assessments saved for this firm.</p>';
  const desks=d.desks.length?d.desks:d.roles;
  if(!P.desk||!desks.includes(P.desk))P.desk=desks[0];
  const latest=(d.drafts.why||[]).filter(x=>x.desk===P.desk).slice(-1)[0];
  if(!P.text&&latest){P.text=latest.text;P.id=latest.id}
  const why=`<div class="prep-why"><label class="s" for="prepDesk">Desk</label>
    <select class="sel" id="prepDesk">${desks.map(x=>`<option ${x===P.desk?"selected":""}>${esc(x)}</option>`).join("")}</select>
    <button class="btn small primary" type="button" data-prep-draft ${P.busy?"disabled":""}>${P.busy?"Drafting…":"Draft"}</button>
    ${d.ai?"":'<p class="s">Needs your Anthropic key. Add it in Settings > Keys.</p>'}
    <textarea class="field firm-text" id="prepWhyText" rows="9" aria-label="Why this firm draft" placeholder="Press Draft, then edit the text here.">${esc(P.text)}</textarea>
    <div class="row"><button class="btn small" type="button" data-prep-copy="why">Copy</button><button class="btn small" type="button" data-prep-save ${P.id?"":"disabled"}>Save as essay</button><span class="s" id="prepMsg" role="status">${esc(P.msg)}</span></div>
    <p class="s">Review and edit before using. HandsOff never sends this. Words marked [check] are guesses: verify them or remove them.</p></div>`;
  return `<div class="prep-head"><h2 id="prepTitle">Interview prep: ${esc(d.firm)}</h2><span class="row"><button class="btn small" type="button" data-prep-print>Print</button><button class="btn small" type="button" data-prep-close>Close</button></span></div>
    ${section("About",about)}${section("Recent news",news)}${section("Your jobs here",jobs)}
    ${section("Technicals by desk",tech)}${section("Behavioral",beh)}
    ${section("Contacts and notes",people+(ints?"<h4>Interviews</h4>"+ints:"")+(d.notes?`<p class="prep-notes">${esc(d.notes)}</p>`:""))}
    ${section("Assessments",ass)}${section("Why this firm",why)}`;
}
function paint(){const d=dlg();const keep=d.querySelector(".prep-body");const top=keep?keep.scrollTop:0;d.innerHTML=`<div class="prep-body">${view()}</div>`;const b=d.querySelector(".prep-body");if(b)b.scrollTop=top}
async function open(key){
  P.key=key;P.data=null;P.error="";P.desk="";P.text="";P.id="";P.msg="";P.busy=false;
  const d=dlg();paint();if(!d.open)d.showModal();
  try{P.data=await api("/api/prep?firm="+encodeURIComponent(key))}catch(e){P.error=e.message}
  paint();
}
async function onClick(e){
  const t=e.target.closest("button");if(!t)return;
  if(t.hasAttribute("data-prep-close"))return dlg().close();
  if(t.hasAttribute("data-prep-print"))return window.print();
  if(t.hasAttribute("data-prep-draft")){
    P.busy=true;P.msg="";paint();
    try{const r=await api("/api/prep/why",{firm:P.data.firm,desk:P.desk});P.text=r.draft.text;P.id=r.draft.id;(P.data.drafts.why||(P.data.drafts.why=[])).push(r.draft)}
    catch(err){P.msg=err.message}
    P.busy=false;paint();
  }else if(t.hasAttribute("data-prep-copy")){
    try{await navigator.clipboard.writeText(P.text);P.msg="Copied."}catch(err){P.msg="Couldn't copy. Select the text and copy it."}
    const m=document.getElementById("prepMsg");if(m)m.textContent=P.msg;
  }else if(t.hasAttribute("data-prep-save")){
    try{await api("/api/prep/why/save-essay",{id:P.id,text:P.text});P.msg="Saved as an essay in your Profile.";toast("Saved as an essay")}
    catch(err){P.msg=err.message}
    const m=document.getElementById("prepMsg");if(m)m.textContent=P.msg;
  }
}
function onChange(e){
  const c=e.target.closest("[data-prep-check]");
  if(c){const s=checked();c.checked?s.add(c.dataset.prepCheck):s.delete(c.dataset.prepCheck);setChecked(s)}
  else if(e.target.id==="prepDesk"){P.desk=e.target.value;P.text="";P.id="";paint()}
}
HO.slot("firm-detail",({firm})=>firm?`<section><button class="btn small" type="button" data-prep-open="${esc(firm)}">Interview prep</button></section>`:"",20);
document.addEventListener("click",e=>{const b=e.target.closest("[data-prep-open]");if(b)open(b.dataset.prepOpen)});

/* Thank-you notes: interviews in the last 14 days. Draft, Copy, Dismiss. Nothing is sent. */
function load(){
  if(T.loading||!S.person)return;
  const who=S.person;T.loading=true;
  api("/api/thankyou").then(r=>{T.data=r},()=>{T.data={due:[],drafts:[]}}).then(()=>{T.loading=false;T.for=who;if(S.person===who&&S.screen==="overview"&&!document.querySelector("dialog[open]")&&!(typeof menuOpen==="function"&&menuOpen()))render()});
}
function tcard(){
  if(T.for!==S.person){load();return ""}
  const d=T.data||{due:[],drafts:[]};
  if(!d.due.length&&!d.drafts.length)return "";
  const due=d.due.map(x=>`<div class="ty-row"><div><b>${esc(x.firm)}</b> <span class="s">${esc(fmtDate(x.date))}</span></div>
    <div class="row"><button class="btn small" type="button" data-ty="draft" data-ty-firm="${esc(x.firm)}" data-ty-date="${esc(x.date)}">Draft</button>${d.ai?`<button class="btn small" type="button" data-ty="draft-ai" data-ty-firm="${esc(x.firm)}" data-ty-date="${esc(x.date)}">Draft with AI</button>`:""}<button class="btn small" type="button" data-ty="dismiss" data-ty-firm="${esc(x.firm)}" data-ty-date="${esc(x.date)}">Dismiss</button></div></div>`).join("");
  const drafts=d.drafts.map(x=>`<div class="ty-row"><div><b>${esc(x.firm)}</b> <span class="s">${esc(fmtDate(x.interview_date))}${x.status==="copied"?" · copied":""}</span>
    <textarea class="field firm-text" rows="7" data-ty-text="${esc(x.id)}" aria-label="Thank-you note for ${esc(x.firm)}">${esc((x.draft.subject?"Subject: "+x.draft.subject+"\n\n":"")+x.draft.body)}</textarea></div>
    <div class="row"><button class="btn small" type="button" data-ty="copy" data-ty-id="${esc(x.id)}" data-ty-firm="${esc(x.firm)}" data-ty-date="${esc(x.interview_date)}">Copy</button><button class="btn small" type="button" data-ty="dismiss" data-ty-firm="${esc(x.firm)}" data-ty-date="${esc(x.interview_date)}">Dismiss</button></div></div>`).join("");
  return `<section class="panel ty-card" aria-label="Thank-you notes"><div class="eyebrow">Thank-you notes</div>${due}${drafts}
    <p class="s">${esc(T.msg||"Drafts stay here for you to edit and copy. HandsOff never sends them.")}</p></section>`;
}
HO.slot("overview-side",tcard,47);
document.addEventListener("click",async e=>{
  const b=e.target.closest("[data-ty]");if(!b||T.busy)return;
  const firm=b.dataset.tyFirm,date=b.dataset.tyDate,act=b.dataset.ty;
  T.busy=true;
  try{
    if(act==="draft"||act==="draft-ai")await api("/api/thankyou",{action:"draft",firm,date,ai:act==="draft-ai"});
    else if(act==="dismiss")await api("/api/thankyou",{action:"dismiss",firm,date});
    else if(act==="copy"){
      const ta=document.querySelector(`[data-ty-text="${CSS.escape(b.dataset.tyId)}"]`);
      try{await navigator.clipboard.writeText(ta?ta.value:"");T.msg="Copied."}catch(err){T.msg="Couldn't copy. Select the text and copy it."}
      await api("/api/thankyou",{action:"copied",firm,date});
    }
    if(act!=="copy")T.msg="";
    T.data=await api("/api/thankyou");
  }catch(err){T.msg=err.message}
  T.busy=false;render();
});
HO.on("person",()=>{T.for=null;T.data=null});
})();
