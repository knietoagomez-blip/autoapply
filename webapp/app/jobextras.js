/* Job extras on Applications and Overview (Dec 3, T2 T4b T6 T7 T8 T14):
   - favorites: a star in front of each row; starred jobs sort first (index.html sortRows)
   - role label (IB, S&T, PE...): guessed here from the title and desk, or picked by hand (tracker column "role");
     a Role filter and a Role sort
   - outcome (assessment, first round, superday, offer, rejected): the person's own, tracker column "outcome"
   - contacts badge: how many people the person saved for that firm on the Firms screen; click opens the firm
   - Remove from tracker (one row, or the ticked rows), with Undo; removed.py keeps job searches from adding it back
   - "A few good fits": the roles the person wants (prefs.json), asked once on Overview and kept in Profile
   ROLES and OUTCOMES must stay equal to job_labels.py (test_job_extras.py checks). */
(function(){
  const ROLES=["IB","S&T","PE","AM","Research","Credit","Risk","Quant","Corp Dev","Consulting","SWE","Other"];
  const OUTCOMES=["assessment","first_round","superday","offer","rejected"];
  const OUT_L={assessment:"Assessment",first_round:"First round",superday:"Superday",offer:"Offer",rejected:"Rejected"};
  /* first match wins: the narrow kinds come before the broad ones (quant trading is Quant, equity research is Research) */
  const GUESS=[
    ["Quant",/\bquant|quantitative|\bstrats?\b/],
    ["Research",/equity research|credit research|investment research|\bresearch analyst/],
    ["PE",/private equity|growth equity|venture capital|\bbuyout|\bpe\b|private capital/],
    ["IB",/investment bank|\bibd?\b|m&a|mergers|leveraged finance|\becm\b|\bdcm\b|restructuring|capital markets|coverage|advisory/],
    ["SWE",/software|\bswe\b|developer|engineer|data scien|technology|\btech\b|cyber/],
    ["S&T",/sales (&|and) trading|s&t|\btrad(ing|er)\b|global markets|\bmarkets\b|structuring|sales\b/],
    ["Risk",/\brisk\b|compliance|audit/],
    ["Credit",/credit|lending|underwriting|loan/],
    ["Corp Dev",/corporate development|corp\.? ?dev|corporate strategy/],
    ["AM",/asset management|investment management|wealth|portfolio|hedge fund|\binvestments?\b|fixed income|equities/],
    ["Consulting",/consult/],
  ];
  const guess=r=>{const t=(" "+(r.title||"")+" "+(r.desk||"")+" ").toLowerCase();
    for(const [k,re] of GUESS)if(re.test(t))return k;return "Other"};
  const of=r=>ROLES.includes(r.role)?r.role:guess(r);
  const X={prefs:null,counts:{},forPerson:null,picking:new Set()};
  HO.role={of,guess,roles:ROLES,match:r=>!S.role||of(r)===S.role,
    order:(a,b)=>ROLES.indexOf(of(a))-ROLES.indexOf(of(b)),wanted:()=>X.prefs?X.prefs.roles:[]};

  async function load(){
    const who=S.person;if(!who)return;X.forPerson=who;
    try{const [p,c]=await Promise.all([api("/api/prefs"),api("/api/firms/contacts")]);
      if(who!==S.person)return;X.prefs=p;X.counts=c.counts||{};X.picking=new Set(p.roles);
      if(S.screen==="overview"||S.screen==="apps"||S.screen==="profile")render();
    }catch(e){/* an older server, or no person yet: no extras, the rest of the page works */}
  }
  HO.on("person",()=>{S.role="";X.prefs=null;X.counts={};load()});
  HO.on("tracker",()=>{if(X.forPerson!==S.person)load()});
  /* contacts change on the Firms screen: read them again when leaving it */
  let last="";HO.on("render",s=>{if(last==="firms"&&s!=="firms")load();last=s});

  const STAR=on=>`<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z" ${on?'fill="currentColor"':""}/></svg>`;
  const fav=r=>r.favorite==="yes";
  HO.slot("row-lead",({row:r})=>`<button type="button" class="favstar ${fav(r)?"on":""}" data-fav="${esc(r.url)}" aria-pressed="${fav(r)}" title="${fav(r)?"Remove from favorites":"Add to favorites"}" aria-label="${fav(r)?"Remove from favorites":"Add to favorites"}: ${esc(r.title||r.firm||"")}">${STAR(fav(r))}</button>`,5);

  const people=r=>X.counts[(r.firm||"").trim()]||0;
  HO.slot("row-badges",({row:r})=>{
    let h=`<span class="pill rolechip" title="${r.role?"Role you picked":"Role guessed from the title"}">${esc(of(r))}</span>`;
    if(OUT_L[r.outcome])h+=`<span class="pill outc out-${r.outcome}">${OUT_L[r.outcome]}</span>`;
    const n=people(r);
    if(n)h+=`<button type="button" class="pill ctc" data-ctc="${esc(r.firm)}" title="Your contacts at ${esc(r.firm)}">${ic("user","width:13px;height:13px")}${n}</button>`;
    return h;
  },20);

  HO.slot("row-menu",({row:r,busy})=>`<button data-fav="${esc(r.url)}">${fav(r)?"Remove from favorites":"Add to favorites"} ${STAR(fav(r))}</button>
    <label class="mrow">Outcome<select class="sel" data-outc="${esc(r.url)}"><option value="">None yet</option>${OUTCOMES.map(k=>`<option value="${k}" ${r.outcome===k?"selected":""}>${OUT_L[k]}</option>`).join("")}</select></label>
    <label class="mrow">Role<select class="sel" data-role="${esc(r.url)}"><option value="">Guess (${esc(guess(r))})</option>${ROLES.map(k=>`<option ${r.role===k?"selected":""}>${esc(k)}</option>`).join("")}</select></label>
    <button data-rm="${esc(r.url)}" class="rm" ${busy?"disabled title=\"After the run\"":""}>Remove from tracker ${ic("x","width:15px;height:15px")}</button>`,45);

  HO.slot("apps-above-table",()=>{
    if(!S.rows.length)return"";
    const n=new Map();for(const r of S.rows){const k=of(r);n.set(k,(n.get(k)||0)+1)}
    return `<div class="locbar"><label for="roleFilter">Role</label><select class="sel" id="roleFilter"><option value="">All roles</option>
      ${ROLES.filter(k=>n.has(k)||S.role===k).map(k=>`<option value="${esc(k)}" ${S.role===k?"selected":""}>${esc(k)} (${n.get(k)||0})</option>`).join("")}</select></div>`;
  },22);

  /* roles picker: once on Overview (first visit), and always in Profile */
  const chips=(id)=>`<div class="rolepick" id="${id}" role="group" aria-label="Roles you want">${ROLES.filter(k=>k!=="Other").map(k=>`<button type="button" class="rchip ${X.picking.has(k)?"on":""}" data-pick="${esc(k)}" aria-pressed="${X.picking.has(k)}">${esc(k)}</button>`).join("")}</div>`;
  HO.slot("fits-head",()=>{
    if(!X.prefs||X.prefs.asked)return"";
    return `<div class="roleask"><b>Which roles do you want most?</b><p class="s">Pick a few and this card shows those first. You can change them in Profile.</p>
      ${chips("rolesAsk")}<div class="row"><button class="btn small primary" id="rolesSave">Save</button><button class="btn small" id="rolesSkip">Not now</button></div></div>`;
  });
  HO.slot("profile-side",()=>X.prefs?`<section class="panel pc-sec roleside"><header><h2>Roles I want</h2></header><p class="s">"A few good fits" on Overview shows these first.</p>${chips("rolesProfile")}</section>`:"");

  async function savePrefs(roles,msg){
    try{X.prefs=await api("/api/prefs",{roles});X.picking=new Set(X.prefs.roles);toast(msg);render()}catch(e){toast(e.message,true)}
  }
  async function remove(urls){
    try{const j=await api("/api/bulk",{action:"remove",urls});setTracker(j);urls.forEach(u=>S.selected.delete(u));loadPeople();render();
      if(j.done&&HO.undoToast)HO.undoToast(j.done===1?"Removed from the tracker":`${j.done} removed from the tracker`,j.undo);
      else if(!j.done)toast(j.refused.length?`Nothing removed (${j.refused[0].why})`:"Nothing removed",true);
    }catch(e){toast(e.message,true);render()}
  }
  HO.removeJobs=remove;

  HO.on("render",()=>{
    const all=s=>document.querySelectorAll(s);
    all("[data-fav]").forEach(b=>b.onclick=e=>{e.preventDefault();const r=S.rows.find(x=>x.url===b.dataset.fav);if(!r)return;
      annotate(r.url,{favorite:!fav(r)},fav(r)?"Removed from favorites":"Added to favorites")});
    all("[data-outc]").forEach(s=>s.onchange=()=>annotate(s.dataset.outc,{outcome:s.value},s.value?"Outcome: "+OUT_L[s.value]:"Outcome cleared"));
    all("[data-role]").forEach(s=>s.onchange=()=>annotate(s.dataset.role,{role:s.value},s.value?"Role: "+s.value:"Role guessed again"));
    all("[data-rm]").forEach(b=>b.onclick=()=>remove([b.dataset.rm]));
    all("[data-ctc]").forEach(b=>b.onclick=e=>{e.preventDefault();HO.openFirm&&HO.openFirm(b.dataset.ctc)});
    const f=document.getElementById("roleFilter");if(f)f.onchange=()=>{S.role=f.value;S.limit=0;render()};
    all("#rolesAsk [data-pick]").forEach(b=>b.onclick=()=>{const k=b.dataset.pick;X.picking.has(k)?X.picking.delete(k):X.picking.add(k);
      b.classList.toggle("on");b.setAttribute("aria-pressed",X.picking.has(k))});
    const sv=document.getElementById("rolesSave");if(sv)sv.onclick=()=>savePrefs([...X.picking],X.picking.size?"Saved your roles":"Saved");
    const sk=document.getElementById("rolesSkip");if(sk)sk.onclick=()=>{X.picking=new Set();savePrefs([],"You can pick roles in Profile any time")};
    all("#rolesProfile [data-pick]").forEach(b=>b.onclick=()=>{const k=b.dataset.pick,s=new Set(X.prefs.roles);s.has(k)?s.delete(k):s.add(k);
      savePrefs([...s],"Roles saved")});
  });
})();
