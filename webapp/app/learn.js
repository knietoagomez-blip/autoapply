/* T8: save the answers typed by hand at a pause. Suggestions come from learn_pending.json (learn.py).
   Nothing is saved without a click, and not while a run is going. Slots: run-pause, run-done, overview-side. */
(()=>{
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const L={items:[],for:null,base:null,edits:{},check:{},timer:{}};
const post=(path,body)=>api(path,body);
const edit=id=>L.edits[id]||(L.edits[id]={});
const val=(it,k)=>edit(it.id)[k]??it[k]??"";
async function refresh(){
  const who=S.person;if(!who)return;
  try{
    const r=await api("/api/learn");
    if(who!==S.person)return;
    const before=JSON.stringify(L.items.map(i=>[i.id,i.ok,i.answer]));
    L.items=r.items||[];L.for=who;
    if(JSON.stringify(L.items.map(i=>[i.id,i.ok,i.answer]))!==before)render();
  }catch(e){/* no suggestions is fine */}
}
const busy=()=>typeof running==="function"&&running();
const kindWord=it=>it.kind==="essay"?"Save as an essay":it.kind==="override"?"You changed an answer":"New answer";
function itemHtml(it){
  const m=val(it,"match"),a=val(it,"answer"),dis=busy()?"disabled":"";
  const long=it.kind==="essay"||String(a).length>120;
  const chk=L.check[it.id];
  const status=chk?checkText(chk):(it.ok?"Matches this question and no other question seen so far.":esc(it.reason||""));
  const good=chk?(chk.valid&&chk.matches_own&&!(chk.hits||[]).length):it.ok;
  return `<li class="lr" data-learn-id="${esc(it.id)}">
   <div class="lr-q"><span class="lr-kind">${kindWord(it)}</span>${esc(it.label)}</div>
   ${it.old_answer?`<div class="lr-old">Before: <b>${esc(String(it.old_answer).slice(0,160))}</b></div>`:""}
   <label class="lr-f">Answer${long?`<textarea data-learn-f="answer" rows="3" ${dis}>${esc(a)}</textarea>`:`<input data-learn-f="answer" value="${esc(a)}" ${dis}>`}</label>
   ${it.kind==="essay"&&!edit(it.id).match?`<div class="lr-old">Used when the question has: <b>${esc((it.keywords||[]).join(", "))}</b></div>`:""}
   <label class="lr-f">${it.kind==="essay"?"Or match with a pattern":"When the question matches"}<input class="lr-rule" data-learn-f="match" value="${esc(m)}" spellcheck="false" autocomplete="off" ${dis}></label>
   <div class="lr-check ${good?"ok":"bad"}" data-learn-check aria-live="polite">${status}</div>
   <div class="lr-btns"><button class="btn small primary" data-learn="save" ${dis||(good||it.kind==="essay"&&!edit(it.id).match&&it.keywords?.length?"":"disabled")}>Save</button><button class="btn small" data-learn="ignore" ${dis}>Ignore</button></div>
  </li>`;
}
function checkText(c){
  if(!c.valid)return esc(c.error||"The pattern doesn't work.");
  if(!c.matches_own)return "This pattern doesn't match the question.";
  if((c.hits||[]).length)return "It also matches: "+esc(c.hits[0].slice(0,80));
  return "Matches this question and no other question seen so far.";
}
function card(){
  const n=L.items.length;if(!n)return "";
  const okAll=L.items.filter(i=>i.ok||i.kind==="essay"&&i.keywords?.length).length;
  return `<section class="panel learn" aria-label="Answers you typed by hand">
   <div class="learn-head"><div><h3>Save ${n} answer${n===1?"":"s"} for next time?</h3>
   <p class="sub">You typed ${n===1?"this":"these"} during a pause. If you save ${n===1?"it":"them"}, HandsOff fills the same question itself next time. Check each pattern first. Nothing is saved until you press Save.</p></div>
   <div class="row"><button class="btn small primary" data-learn="all" ${busy()||!okAll?"disabled":""}>Save all</button><button class="btn small" data-learn="none" ${busy()?"disabled":""}>Ignore all</button></div></div>
   ${busy()?`<p class="s">You can save these when the run ends.</p>`:""}
   <ul class="lr-list">${L.items.map(itemHtml).join("")}</ul></section>`;
}
HO.slot("run-done",()=>L.for===S.person?card():"",30);
HO.slot("overview-side",()=>L.for===S.person&&S.screen==="overview"&&!busy()?card():"",30);
HO.slot("run-pause",()=>{
  if(!L.base||L.for!==S.person)return "";
  const n=L.items.filter(i=>!L.base.has(i.id)).length;
  return n?`<p class="learn-note s">You changed ${n} answer${n===1?"":"s"} so far in this run. You can save ${n===1?"it":"them"} when the run ends.</p>`:"";
},30);
function payload(ids){
  return ids.map(id=>{const it=L.items.find(x=>x.id===id),e=edit(id),o={id};
    if(e.match!==undefined&&e.match!==it.match)o.match=e.match;
    if(e.answer!==undefined&&e.answer!==it.answer)o.answer=e.answer;return o});
}
async function save(ids){
  try{
    const r=await post("/api/learn/save",{items:payload(ids)});
    L.items=r.items||[];ids.forEach(id=>{delete L.edits[id];delete L.check[id]});
    S.profile=null;
    toast(`Saved ${r.saved} answer${r.saved===1?"":"s"}. HandsOff will use ${r.saved===1?"it":"them"} next time.`);
  }catch(e){toast(e.message,true)}
  render();
}
async function ignore(ids){
  try{const r=await post("/api/learn/ignore",{ids});L.items=r.items||[];ids.forEach(id=>{delete L.edits[id];delete L.check[id]})}
  catch(e){toast(e.message,true)}
  render();
}
document.addEventListener("click",e=>{
  const b=e.target.closest&&e.target.closest("[data-learn]");if(!b||b.disabled)return;
  const li=b.closest("[data-learn-id]"),id=li&&li.dataset.learnId,k=b.dataset.learn;
  if(k==="save")save([id]);
  else if(k==="ignore")ignore([id]);
  else if(k==="all")save(L.items.filter(i=>i.ok||i.kind==="essay"&&i.keywords?.length).map(i=>i.id));
  else if(k==="none")ignore(L.items.map(i=>i.id));
});
document.addEventListener("input",e=>{
  const f=e.target.closest&&e.target.closest("[data-learn-f]");if(!f)return;
  const li=f.closest("[data-learn-id]"),id=li.dataset.learnId,it=L.items.find(x=>x.id===id);if(!it)return;
  edit(id)[f.dataset.learnF]=f.value;
  if(f.dataset.learnF!=="match")return;
  clearTimeout(L.timer[id]);
  L.timer[id]=setTimeout(async()=>{
    try{
      const c=await post("/api/learn/test",{match:f.value,label:it.label});L.check[id]=c;
      const box=li.querySelector("[data-learn-check]"),good=c.valid&&c.matches_own&&!(c.hits||[]).length;
      if(box){box.innerHTML=checkText(c);box.className="lr-check "+(good?"ok":"bad")}
      const sv=li.querySelector('[data-learn="save"]');if(sv&&!busy())sv.disabled=!good;
    }catch(err){/* the server checks again when saving */}
  },300);
});
HO.on("person",()=>{L.items=[];L.for=null;L.base=null;L.edits={};L.check={};refresh()});
HO.on("run-event",e=>{
  if(e.type==="start"){L.base=new Set(L.items.map(i=>i.id))}
  if(e.type==="resume")setTimeout(refresh,1500);  // the pause code writes its notes just after Enter
});
HO.on("run-end",()=>refresh());
if(typeof S!=="undefined"&&S.person)setTimeout(refresh,0);
})();
