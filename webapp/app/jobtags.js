/* Job tags (Dec 2026, F3 / F4): class year and visa sponsorship hints on Applications.
   - tags come from GET /api/job-tags ({url: {class_years, grad_years, sponsorship, us_auth_required}}), written by find_jobs next to the tracker;
     a job with no tag is never hidden
   - badges in `row-badges`: "Sophomores", "No sponsorship", "US work auth"
   - filter bar in `apps-above-table` (order 24): Class year, and "Hide jobs that won't sponsor" when the person said they need sponsorship
   - Settings > Job filters: class year and "I will need visa sponsorship" (prefs.json)
   The filter joins filtered() through HO.role.match (index.html has no generic filter hook). S.cy: undefined = use the saved
   class year, "any" = all, else a class year; S.nospon = hide "no sponsorship" jobs. views.js keeps both in saved views. */
(function(){
  const YEARS=["freshman","sophomore","junior","senior"];
  const PLURAL={freshman:"Freshmen",sophomore:"Sophomores",junior:"Juniors",senior:"Seniors",graduate:"Grad students"};
  const T={tags:{},prefs:null,forPerson:null,at:0};
/* background loads redraw only a screen that shows their data, and never under an open row menu, an open dialog or a box being typed in */
let qt=null;const quiet=(...screens)=>{clearTimeout(qt);if(screens.length&&!screens.includes(S.screen))return;const a=document.activeElement;
  if((typeof menuOpen==="function"&&menuOpen())||document.querySelector("dialog[open]")||(a&&a.closest&&a.closest("#view")&&a.matches("input,textarea,select,[contenteditable]"))){qt=setTimeout(()=>quiet(...screens),400);return}render()};
  const cy=()=>{const v=S.cy!==undefined?S.cy:(T.prefs&&T.prefs.class_year)||"";return v==="any"?"":v};
  const tagOf=r=>T.tags[r.url]||null;
  const classOk=r=>{const c=cy(),t=tagOf(r);return!c||!t||!t.class_years.length||t.class_years.includes(c)};
  const sponOk=r=>{const t=tagOf(r);return!(S.nospon&&T.prefs&&T.prefs.needs_sponsorship&&t&&t.sponsorship==="no")};
  const match=r=>classOk(r)&&sponOk(r);
  HO.tags={match,tagOf,cy};
  if(HO.role){const base=HO.role.match;HO.role.match=r=>base(r)&&match(r)}

  async function load(force){
    const who=S.person;if(!who)return;
    if(!force&&T.forPerson===who&&Date.now()-T.at<15000)return;
    T.forPerson=who;T.at=Date.now();
    try{
      const [t,p]=await Promise.all([api("/api/job-tags"),api("/api/prefs")]);
      if(who!==S.person)return;
      const changed=JSON.stringify(t.tags)!==JSON.stringify(T.tags)||JSON.stringify(p)!==JSON.stringify(T.prefs);
      T.tags=t.tags||{};T.prefs=p;
      if(changed&&(S.screen==="apps"||S.screen==="overview"))quiet();
    }catch(e){/* an older server: no tags, nothing is hidden */}
  }
  HO.on("person",()=>{T.tags={};T.prefs=null;T.forPerson=null;T.at=0;S.cy=undefined;S.nospon=false;load(true)});
  HO.on("tracker",()=>load(false));

  HO.slot("row-badges",({row:r})=>{
    const t=tagOf(r);if(!t)return"";
    let h="";
    const ys=t.class_years;
    if(ys.length&&ys.length<4)h+=`<span class="pill jt-year" title="The posting names these class years">${esc(ys.map(y=>PLURAL[y]||y).join(", "))}</span>`;
    if(t.sponsorship==="no")h+=`<span class="pill jt-no" title="The posting says it won't sponsor a visa">No sponsorship</span>`;
    if(t.us_auth_required)h+=`<span class="pill jt-auth" title="The posting asks for US work authorization, citizenship or a clearance">US work auth</span>`;
    return h;
  },25);

  HO.slot("apps-above-table",()=>{
    if(!T.prefs||!Object.keys(T.tags).length)return"";
    const c=cy();
    const sel=`<label for="cyFilter">Class year</label><select class="sel" id="cyFilter"><option value="any" ${c?"":"selected"}>Any</option>${YEARS.concat(c==="graduate"?["graduate"]:[]).map(y=>`<option value="${y}" ${c===y?"selected":""}>${esc(y[0].toUpperCase()+y.slice(1))}</option>`).join("")}</select>`;
    const sp=T.prefs.needs_sponsorship?`<label class="jt-check"><input type="checkbox" id="nosponFilter" ${S.nospon?"checked":""}> Hide jobs that won't sponsor</label>`:"";
    return `<div class="locbar jt-bar">${sel}${sp}</div>`;
  },24);

  HO.on("render",()=>{
    const f=document.getElementById("cyFilter");
    if(f)f.onchange=()=>{S.cy=f.value;render()};
    const n=document.getElementById("nosponFilter");
    if(n)n.onchange=()=>{S.nospon=n.checked;render()};
  });

  /* Settings > Job filters */
  const cur=()=>(T.prefs&&T.prefs.class_year)||"";
  HO.slot("settings",()=>`<fieldset class="jt-set"><legend>Job filters</legend>
    <label class="mrow" for="jtClass">My class year</label>
    <select class="sel" id="jtClass"><option value="">Not set</option>${YEARS.concat("graduate").map(y=>`<option value="${y}" ${cur()===y?"selected":""}>${esc(y[0].toUpperCase()+y.slice(1))}</option>`).join("")}</select>
    <label class="themeopt"><input type="checkbox" id="jtSponsor" ${T.prefs&&T.prefs.needs_sponsorship?"checked":""}> I will need visa sponsorship</label>
    <span class="s">Applications then starts on your class year and can hide jobs that say they won't sponsor. Jobs that say nothing are never hidden.</span></fieldset>`,60);
  async function savePref(body){
    try{T.prefs=await api("/api/prefs",body);S.cy=undefined;if(!T.prefs.needs_sponsorship)S.nospon=false;toast("Saved");render()}
    catch(e){toast(e.message||"Couldn't save")}
  }
  HO.on("settings-open",()=>{
    const body=document.getElementById("settingsBody");if(!body||body.dataset.jtBound)return;body.dataset.jtBound="1";
    body.addEventListener("change",e=>{
      if(e.target.id==="jtClass")savePref({class_year:e.target.value});
      else if(e.target.id==="jtSponsor")savePref({needs_sponsorship:e.target.checked});
    });
  });
})();
