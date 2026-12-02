/* R2: editable Question rules and Essays tabs on the Profile screen. Saves go through /api/profile/rules and
   /api/profile/essays, which edit profile.yaml as text (comments survive) and are refused during a run. */
window.ProfileForm=(()=>{
  let data=null,cov=null,person=null,error="",status="",busy=false,draft=null;
  const BLOCKS=[["answers","Dropdown and Yes/No questions","e.g. (?i)sponsor","e.g. No"],
    ["text_answers","Text box answers","e.g. (?i)how did you hear","e.g. LinkedIn"],
    ["never_answer","Never answer (always pause)","e.g. (?i)salary",""]];
  const fresh=()=>{draft={};for(const [k] of BLOCKS)draft[k]=(data[k]||[]).map((r,i)=>({...r,orig:i,dirty:false}));
    draft.essays=(data.essays||[]).map((r,i)=>({...r,keywords:(r.keywords||[]).join(", "),orig:i,dirty:false}))};
  const changed=keys=>keys.some(k=>draft[k].length!==(data[k]||[]).length||draft[k].some((r,i)=>r.dirty||r.orig!==i));
  async function load(){person=S.person;data=null;cov=null;error="";status="";render();
    try{const d=await api("/api/profile/rules");if(person!==S.person)return;data=d;fresh();render();loadCoverage()}
    catch(e){error=e.message;render()}}
  async function loadCoverage(){try{const c=await api("/api/profile/coverage");if(person===S.person){cov=c;render()}}catch(e){cov={error:e.message};render()}}
  const btn=(attr,label,text)=>`<button class="btn small" type="button" ${attr} aria-label="${esc(label)}">${text}</button>`;
  const moves=(k,i,n,what)=>btn(`data-pf-up="${k}:${i}" ${i===0?"disabled":""}`,`Move ${what} ${i+1} up`,"↑")+btn(`data-pf-down="${k}:${i}" ${i===n-1?"disabled":""}`,`Move ${what} ${i+1} down`,"↓")+btn(`data-pf-del="${k}:${i}"`,`Delete ${what} ${i+1}`,"Delete");
  function meter(){
    if(!cov)return `<div class="pf-cov"><p class="s">Checking common questions…</p></div>`;
    if(cov.error)return `<div class="pf-cov"><p class="err">${esc(cov.error)}</p></div>`;
    const pct=cov.total?Math.round(100*cov.answered/cov.total):0,miss=cov.questions.filter(q=>q.state!=="answered");
    return `<div class="pf-cov"><h2>Common questions</h2><p class="s"><b>${cov.answered} of ${cov.total}</b> get an answer from your rules or HandsOff's built-in ones.</p>
      <div class="pf-meter" role="meter" aria-label="Common questions answered" aria-valuemin="0" aria-valuemax="${cov.total}" aria-valuenow="${cov.answered}"><span style="width:${pct}%"></span></div>
      ${miss.length?`<h3>Not answered yet</h3><ul class="pf-miss">${miss.map(q=>`<li><span>${esc(q.q)} <small class="s">${q.state==="pauses"?"The run pauses for this.":"No rule matches."}</small></span>${btn(`data-pf-addq="${esc(q.q)}"`,`Add a rule for: ${q.q}`,"Add a rule")}</li>`).join("")}</ul>`:'<p class="s">Every common question gets an answer.</p>'}</div>`;
  }
  function rules(){
    if(error)return `<div class="panel"><p class="err">${esc(error)}</p><button class="btn" type="button" id="pfRetry">Try again</button></div>`;
    if(!data||person!==S.person){if(person!==S.person)setTimeout(load);return `<div class="panel"><p class="s">Loading rules…</p></div>`}
    const block=([k,title,ph1,ph2])=>{const rows=draft[k];const what=k==="never_answer"?"pattern":"rule";
      return `<section class="pf-block" data-pf-block="${k}"><h2>${title}</h2>
      ${k==="never_answer"?'<p class="s">A question matching one of these patterns always pauses for you, even if another rule would answer it.</p>':'<p class="s">Top to bottom: the first pattern that matches the question wins.</p>'}
      <div class="pf-rows">${rows.map((r,i)=>`<div class="pf-row" data-pf-row="${k}:${i}"><span class="pf-i">${i+1}</span>
        <input class="field pf-match" data-pf-f="${k}:${i}:match" value="${esc(r.match)}" placeholder="${esc(ph1)}" aria-label="${esc(title)} ${what} ${i+1} pattern" spellcheck="false">
        ${k==="never_answer"?"":`<input class="field pf-answer" data-pf-f="${k}:${i}:answer" value="${esc(r.answer)}" placeholder="${esc(ph2)}" aria-label="${esc(title)} ${what} ${i+1} answer">`}
        <span class="pf-act">${moves(k,i,rows.length,what)}</span></div>`).join("")||'<p class="s">None yet.</p>'}</div>
      ${btn(`data-pf-add="${k}"`,`Add to ${title}`,k==="never_answer"?"Add a pattern":"Add a rule")}</section>`};
    return `<div class="pf">${meter()}${BLOCKS.map(block).join("")}${saveBar(["answers","text_answers","never_answer"])}</div>`;
  }
  function essays(){
    if(error)return `<div class="panel"><p class="err">${esc(error)}</p><button class="btn" type="button" id="pfRetry">Try again</button></div>`;
    if(!data||person!==S.person){if(person!==S.person)setTimeout(load);return `<div class="panel"><p class="s">Loading essays…</p></div>`}
    const rows=draft.essays;
    return `<div class="pf"><p class="sub" style="margin:0">Saved answers for essay boxes. An essay is used when all its keywords appear in the question (most keywords wins), or when its pattern matches. The short version is used when the full answer doesn't fit.</p>
      <div class="pf-rows">${rows.map((r,i)=>`<div class="panel pf-essay" data-pf-row="essays:${i}"><div class="pf-essay-head"><b>Essay ${i+1}</b><span class="pf-act">${moves("essays",i,rows.length,"essay")}</span></div>
        <label>Keywords (comma separated)<input class="field" data-pf-f="essays:${i}:keywords" value="${esc(r.keywords)}" placeholder="e.g. why, our firm"></label>
        <label>Or a pattern<input class="field" data-pf-f="essays:${i}:match" value="${esc(r.match)}" placeholder="e.g. (?i)why .{0,30}(us|firm)" spellcheck="false"></label>
        <label>Answer<textarea class="field" rows="5" data-pf-f="essays:${i}:answer">${esc(r.answer)}</textarea></label>
        <label>Short version (optional)<textarea class="field" rows="2" data-pf-f="essays:${i}:short">${esc(r.short)}</textarea></label></div>`).join("")||'<p class="s">No essays yet.</p>'}</div>
      ${btn('data-pf-add="essays"',"Add an essay","Add an essay")}${saveBar(["essays"])}</div>`;
  }
  const saveBar=keys=>`<div class="row pf-save"><button class="btn primary" type="button" data-pf-save="${keys.join(",")}" ${busy?"disabled":""}>Save</button><button class="btn" type="button" data-pf-undo ${changed(keys)?"":"disabled"}>Undo changes</button><span class="s" id="pfStatus" aria-live="polite">${esc(status||(changed(keys)?"Unsaved changes":""))}</span></div>`;
  // Other screens can re-render the page at any time; bind() puts focus back where it was.
  let want=null;
  const focus=sel=>{want=sel;requestAnimationFrame(()=>document.querySelector(sel)?.focus())};
  const selOf=el=>{for(const a of ["pfF","pfUp","pfDown","pfDel","pfAdd","pfAddq","pfSave"])if(el.dataset[a]!=null)return `[data-${a.replace(/[A-Z]/g,c=>"-"+c.toLowerCase())}="${CSS.escape(el.dataset[a])}"]`;return null};
  function payload(k){return draft[k].map(r=>{if(r.orig!=null&&!r.dirty)return {orig:r.orig};
    const o={orig:r.orig};if(k==="essays"){o.keywords=r.keywords;o.match=r.match;o.answer=r.answer;o.short=r.short}
    else{o.match=r.match;if(k!=="never_answer")o.answer=r.answer}return o})}
  async function save(keys){busy=true;status="Saving…";render();
    const body={base:data.base};keys.forEach(k=>body[k]=payload(k));
    try{data=await api(keys[0]==="essays"?"/api/profile/essays":"/api/profile/rules",body);fresh();status="Saved in profile.yaml.";
      if(typeof loadProfile==="function")loadProfile().then(()=>{S.test=null;render()}).catch(()=>{});
      cov=null;loadCoverage()}
    catch(e){status=e.message}
    finally{busy=false;render();focus("[data-pf-save]")}}
  function bind(){
    const root=document.querySelector(".pf");const retry=document.getElementById("pfRetry");if(retry)retry.onclick=load;
    if(!root)return;
    root.addEventListener("focusin",e=>{want=selOf(e.target)});
    root.addEventListener("focusout",e=>{if(!e.relatedTarget||!root.contains(e.relatedTarget))setTimeout(()=>{if(!document.querySelector(".pf")?.contains(document.activeElement)&&document.activeElement!==document.body)want=null})});
    if(want){const el=root.querySelector(want);if(el&&document.activeElement!==el&&(document.activeElement===document.body||!document.activeElement)){el.focus();if(el.setSelectionRange&&typeof el.value==="string")try{el.setSelectionRange(el.value.length,el.value.length)}catch(_){}}}
    root.addEventListener("input",e=>{const f=e.target.dataset.pfF;if(!f)return;const [k,i,field]=f.split(":");const r=draft[k][+i];r[field]=e.target.value;r.dirty=true;
      const st=document.getElementById("pfStatus");if(st&&!busy){status="";st.textContent="Unsaved changes"}
      const undo=root.querySelector("[data-pf-undo]");if(undo)undo.disabled=false});
    root.addEventListener("click",e=>{const b=e.target.closest("button");if(!b||!root.contains(b))return;const d=b.dataset;
      const at=v=>{const [k,i]=v.split(":");return [k,+i]};
      if(d.pfUp||d.pfDown){const [k,i]=at(d.pfUp||d.pfDown),j=d.pfUp?i-1:i+1,rows=draft[k];if(j<0||j>=rows.length)return;[rows[i],rows[j]]=[rows[j],rows[i]];status="";render();
        focus(`[data-pf-${d.pfUp?"up":"down"}="${k}:${j}"]:not([disabled]),[data-pf-${d.pfUp?"down":"up"}="${k}:${j}"]`);return}
      if(d.pfDel){const [k,i]=at(d.pfDel);draft[k].splice(i,1);status="";render();focus(`[data-pf-add="${k}"]`);return}
      if(d.pfAdd){const k=d.pfAdd;draft[k].push(k==="essays"?{keywords:"",match:"",answer:"",short:"",orig:null,dirty:true}:{match:"",answer:"",orig:null,dirty:true});status="";render();
        focus(`[data-pf-f="${k}:${draft[k].length-1}:${k==="essays"?"keywords":"match"}"]`);return}
      if(d.pfAddq!=null){const q=cov&&cov.questions.find(x=>x.q===d.pfAddq);draft.answers.push({match:(q&&q.suggest)||"",answer:"",orig:null,dirty:true});status="";render();
        focus(`[data-pf-f="answers:${draft.answers.length-1}:answer"]`);return}
      if(d.pfUndo!=null){fresh();status="";render();return}
      if(d.pfSave)save(d.pfSave.split(","));
    });
  }
  // The page also emits "person" once at startup, after the tracker and profile load; that can land after the
  // rules tab already loaded (and was edited), so only a real switch to someone else resets the form.
  HO.on("person",()=>{if(data&&person===S.person)return;data=null;cov=null;person=null;draft=null;if(S.ptab==="rules"||S.ptab==="essays")load()});
  return {load,rules,essays,bind,dirty:()=>!!(data&&draft&&changed(["answers","text_answers","never_answer","essays"]))};
})();
