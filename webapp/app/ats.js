/* job system (T50): a badge and support level on every job row, and a filter and sort on Applications.
   Everything here stays away unless the tracker has the ats column (ats_backfill.py adds it).
   ATS_SUPPORT is the same table as SUPPORT in ats.py; test_ats.py checks they match. */
const ATS_SUPPORT={Workday:"Tested to review",Greenhouse:"Tested to review",Phenom:"Tested to review",Oracle:"Tested to review",iCIMS:"Partial"};
const ATS_LEVELS={"Tested to review":["tested",0],Partial:["partial",1],Untested:["untested",2]};
const atsOn=()=>S.rows.some(r=>r.ats!==undefined);
const atsOf=r=>String(r.ats||"").trim()||"Unknown";
const atsSupport=name=>ATS_SUPPORT[name]||"Untested";
const atsMatch=r=>!S.ats||!atsOn()||atsOf(r)===S.ats;
/* sort: tested first, then partial, then untested; by name inside each */
const atsOrder=(a,b)=>ATS_LEVELS[atsSupport(atsOf(a))][1]-ATS_LEVELS[atsSupport(atsOf(b))][1]
  ||atsOf(a).localeCompare(atsOf(b))||(b.found||"").localeCompare(a.found||"");
HO.ats={on:atsOn,match:atsMatch,order:atsOrder};

HO.slot("row-badges",({row})=>{
  if(!atsOn())return"";
  const name=atsOf(row),level=atsSupport(name);
  return `<span class="atsline"><span class="atsb" title="Job system">${esc(name)}</span><span class="atss ats-${ATS_LEVELS[level][0]}" title="How far this job system has been run for real">${level}</span></span>`;
},5);

HO.slot("apps-above-table",()=>{
  if(!atsOn())return"";
  const n={};for(const r of S.rows)n[atsOf(r)]=(n[atsOf(r)]||0)+1;
  if(S.ats&&!n[S.ats])n[S.ats]=0;   /* a saved view can ask for one this person has none of: keep it choosable */
  const names=Object.keys(n).sort((a,b)=>ATS_LEVELS[atsSupport(a)][1]-ATS_LEVELS[atsSupport(b)][1]||a.localeCompare(b));
  return `<div class="atsbar"><label for="atsFilter">Job system</label><select class="sel" id="atsFilter">
    <option value="">All job systems</option>${names.map(k=>`<option value="${esc(k)}" ${S.ats===k?"selected":""}>${esc(k)} (${n[k]}) · ${atsSupport(k)}</option>`).join("")}</select></div>`;
},20);

HO.on("render",()=>{
  const f=document.getElementById("atsFilter");
  if(f)f.onchange=()=>{S.ats=f.value;render()};
});
/* switching people: views.js clears S.ats, then restores that person's last one (it loads before this file) */
