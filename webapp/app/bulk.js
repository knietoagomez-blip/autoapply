/* bulk (T39): Skip / Mark sent / Retry later for the ticked rows, with Undo. Talks to POST /api/bulk (bulk.py). */
(function(){
  let armed="";   // "Mark N as sent?" waits for a second click; holds the picked urls it was asked for
  let armTimer=null;
  const ids=()=>[...S.selected].filter(u=>S.rows.some(r=>r.url===u));
  const key=u=>u.slice().sort().join("\n");
  const idle=()=>!(typeof running==="function"&&running());

  HO.slot("apps-actions",()=>{
    const u=ids();if(!u.length)return"";
    const off=idle()?"":"disabled title=\"After the run\"";
    const sure=armed&&armed===key(u);
    return `<span class="bulkbar" role="group" aria-label="Bulk actions">`
      +(S.approval?"":`<button class="btn" id="bkSkip" ${off}>Skip ${u.length}</button>`)
      +`<button class="btn ${sure?"primary":""}" id="bkSent" ${off}>${sure?`Mark ${u.length} as sent?`:`Mark ${u.length} sent`}</button>`
      +`<button class="btn" id="bkRetry" ${off}>Retry ${u.length} later</button>`
      +(HO.removeJobs?`<button class="btn" id="bkRemove" ${off}>Remove ${u.length}</button>`:"")+`</span>`;
  },40);

  function disarm(){armed="";clearTimeout(armTimer)}

  function undoToast(text,items){
    document.querySelectorAll(".bulktoast").forEach(e=>e.remove());
    const t=document.createElement("div");t.className="bulktoast";t.setAttribute("role","status");
    t.innerHTML=`<span></span><button type="button">Undo</button>`;
    t.firstChild.textContent=text+". ";
    const gone=()=>{clearTimeout(h);t.remove()};
    const h=setTimeout(gone,8000);
    t.querySelector("button").onclick=async()=>{
      gone();
      try{const j=await api("/api/bulk",{action:"restore",items});setTracker(j);toast(j.done?"Undone":"Nothing to undo, those rows changed");loadPeople();render()}
      catch(e){toast(e.message,true)}
    };
    document.body.appendChild(t);
  }

  HO.undoToast=undoToast;

  async function run(action,label){
    const urls=ids();if(!urls.length)return;
    disarm();
    try{
      const j=await api("/api/bulk",{action,urls});
      setTracker(j);S.selected.clear();loadPeople();render();
      if(j.done)undoToast(`${j.done} ${label}`+(j.refused.length?`, ${j.refused.length} left alone (${j.refused[0].why})`:""),j.undo);
      else toast(j.refused.length?`Nothing changed (${j.refused[0].why})`:"Nothing changed",true);
    }catch(e){toast(e.message,true);render()}
  }

  HO.on("render",screen=>{
    if(screen!=="apps")return;
    const el=id=>document.getElementById(id);
    if(el("bkSkip"))el("bkSkip").onclick=()=>run("skip","skipped");
    if(el("bkRetry"))el("bkRetry").onclick=()=>run("retry","set to retry later");
    if(el("bkRemove"))el("bkRemove").onclick=()=>{disarm();HO.removeJobs(ids())};
    if(el("bkSent"))el("bkSent").onclick=()=>{
      const u=ids();
      if(armed===key(u))return run("sent","marked sent");
      armed=key(u);clearTimeout(armTimer);armTimer=setTimeout(()=>{armed="";if(S.screen==="apps")render()},5000);render();
      el("bkSent")&&el("bkSent").focus();
    };
    if(armed&&armed!==key(ids()))disarm();
  });
  HO.on("person",disarm);
})();
