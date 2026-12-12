/* M3: early-recruiting extras. (1) Calendar: a "Show estimated openings" checkbox (localStorage aa_opens) and a legend line.
   (2) Programs: a "Suggested early programs" card (slot programs-top) with "Add to Programs". (3) Applications row menu:
   "Add assessment due date". Data: GET /api/early-programs, POST /api/early-programs/add, POST /api/assessments.
   Estimated dates come from last year's opening day; a date the firm states says so. Nothing here applies to anything. */
(()=>{
const ES={items:null,for:null,loading:false,error:"",open:false};
const on=()=>localGet("opens")!=="0";
/* background loads redraw only a screen that shows their data, and never under an open row menu, an open dialog or a box being typed in */
let qt=null;const quiet=(...screens)=>{clearTimeout(qt);if(screens.length&&!screens.includes(S.screen))return;const a=document.activeElement;
  if((typeof menuOpen==="function"&&menuOpen())||document.querySelector("dialog[open]")||(a&&a.closest&&a.closest("#view")&&a.matches("input,textarea,select,[contenteditable]"))){qt=setTimeout(()=>quiet(...screens),400);return}render()};
HO.calendarFilter.push(e=>e.kind!=="opens"||on());

/* ----- Calendar ----- */
HO.on("render",scr=>{
  if(scr!=="calendar")return;
  const bar=document.querySelector("#calPanel .cal-bar");if(!bar||document.getElementById("opensToggle"))return;
  const w=document.createElement("div");w.className="earlycal-opts";
  w.innerHTML=`<label class="pgtoggle"><input type="checkbox" id="opensToggle" ${on()?"checked":""}> Show estimated openings</label>
    <span class="s">Estimated from last year. Check the firm's site.</span>`;
  bar.after(w);
  document.getElementById("opensToggle").onchange=e=>{localSet("opens",e.target.checked?"1":"0");render()};
});

/* ----- Programs: Suggested early programs ----- */
const KIND_L={insight:"Insight",diversity:"Diversity",early_id:"Early ID",fellowship:"Fellowship"};
const YEAR_L={freshman:"Freshman",sophomore:"Sophomore",junior:"Junior",senior:"Senior"};
async function load(){
  const who=S.person;ES.loading=true;
  try{const j=await api("/api/early-programs");if(who!==S.person)return;ES.items=j.items;ES.error=""}
  catch(e){if(who!==S.person)return;ES.items=[];ES.error=e.message}
  finally{ES.loading=false;ES.for=who}
  quiet("programs");
}
function card(){
  if(ES.for!==S.person&&!ES.loading)load();
  if(ES.items===null)return"";
  const todo=ES.items.filter(i=>!i.in_programs);
  if(!todo.length&&!ES.error)return"";
  const shown=ES.open?todo:todo.slice(0,4);
  return `<div class="panel earlyprog"><div class="row"><div><h2>Suggested early programs</h2>
    <p class="sub">Insight, diversity and early-ID programs that open before most internships. Add one to track it here. Dates are estimated from last year, so check the firm's site. Nothing is applied to for you.</p></div></div>
    ${ES.error?`<p class="s" role="alert">${esc(ES.error)}</p>`:""}
    <ul class="earlylist">${shown.map(i=>`<li><div><a href="${esc(i.url)}" target="_blank" rel="noopener">${esc(i.firm)}: ${esc(i.program)}</a>
      <div class="s">${esc(KIND_L[i.kind]||i.kind)} · ${i.class_years.map(y=>esc(YEAR_L[y]||y)).join(", ")}${i.next_open?` · opens about ${esc(fmtDate(i.next_open))}${i.approximate?" (month)":""}, ${esc(i.basis)}`:""}</div></div>
      <button class="btn small" type="button" data-early="${esc(i.id)}">Add to Programs</button></li>`).join("")}</ul>
    ${todo.length>4?`<button class="btn small" type="button" data-earlymore>${ES.open?"Show fewer":`Show all ${todo.length}`}</button>`:""}</div>`;
}
HO.slot("programs-top",card,50);
HO.on("person",()=>{ES.items=null;ES.for=null;ES.error=""});
HO.on("render",scr=>{
  if(scr!=="programs")return;
  document.querySelectorAll("[data-early]").forEach(b=>b.onclick=async()=>{
    b.disabled=true;
    try{const j=await api("/api/early-programs/add",{id:b.dataset.early});
      toast(j.created?"Added to Programs":"Already in Programs");
      const it=ES.items.find(x=>x.id===b.dataset.early);if(it)it.in_programs=true;
      if(HO.programsReload)HO.programsReload();else render()}
    catch(e){toast(e.message,true);b.disabled=false}});
  const m=document.querySelector("[data-earlymore]");if(m)m.onclick=()=>{ES.open=!ES.open;render()};
});

/* ----- Applications: assessment due date ----- */
let vendors=null;
function dlg(){
  let d=document.getElementById("asmtDlg");if(d)return d;
  d=document.createElement("dialog");d.id="asmtDlg";d.className="note";d.setAttribute("aria-labelledby","asmtTitle");
  document.body.appendChild(d);return d;
}
async function openDlg(r){
  if(!vendors){try{vendors=(await api("/api/assessments")).vendors||[]}catch(e){toast(e.message,true);return}}
  const d=dlg(),firm=String(r.firm||"").split("|")[0].trim();
  d.innerHTML=`<form method="dialog" class="asmtform"><h3 id="asmtTitle">Add assessment due date</h3>
    <p class="s">It shows on your Calendar with a link to practice.</p>
    <label class="mrow">Firm<input class="field" id="asmtFirm" value="${esc(firm)}" maxlength="120"></label>
    <label class="mrow">Vendor<select class="sel" id="asmtVendor">${(vendors||[]).map(v=>`<option>${esc(v)}</option>`).join("")}</select></label>
    <label class="mrow">Due date<input class="field" id="asmtDue" type="date" required></label>
    <p class="s" id="asmtErr" role="alert"></p>
    <div class="row"><button class="btn" type="button" id="asmtCancel">Cancel</button><button class="btn primary" type="button" id="asmtSave">Save</button></div></form>`;
  d.querySelector("#asmtCancel").onclick=()=>d.close();
  d.querySelector("#asmtSave").onclick=async()=>{
    const due=d.querySelector("#asmtDue").value,err=d.querySelector("#asmtErr");
    if(!due){err.textContent="Pick the due date.";return}
    try{await api("/api/assessments",{action:"add",firm:d.querySelector("#asmtFirm").value,vendor:d.querySelector("#asmtVendor").value,due,
        url:/^https:\/\//.test(r.url||"")?r.url:""});
      d.close();toast("Assessment added to your Calendar")}
    catch(e){err.textContent=e.message}};
  if(!d.open)d.showModal();
}
HO.slot("row-menu",({row:r})=>`<button data-asmt="${esc(r.url)}">Add assessment due date</button>`,60);
HO.on("render",()=>{
  document.querySelectorAll("[data-asmt]").forEach(b=>b.onclick=e=>{e.preventDefault();
    const r=S.rows.find(x=>x.url===b.dataset.asmt);if(r)openDlg(r)});
});
})();
