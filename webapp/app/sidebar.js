/* Sidebar "This week" card: sent vs weekly goal, streak, what is next. Chunk A. */
(function(){
  const pad=n=>String(n).padStart(2,"0");
  const ymd=d=>`${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`;
  const addDays=(d,n)=>{const x=new Date(d.getFullYear(),d.getMonth(),d.getDate()+n);return x};
  const goalKey=()=>"goal_"+(S.person||"");
  function goal(){const n=parseInt(localGet(goalKey()),10);return n>=1&&n<=50?n:5}
  /* Pure: numbers for the card from a history object and a date. Exposed as HO.weekStats for tests. */
  function stats(h,today){
    const jobs=Object.values((h&&h.jobs)||{});
    const mon=addDays(today,-((today.getDay()+6)%7)),from=ymd(mon),to=ymd(addDays(mon,6));
    const week=jobs.filter(j=>j.sent&&j.sent>=from&&j.sent<=to).length;
    const days=new Set(jobs.filter(j=>j.sent&&!j.approx).map(j=>j.sent));
    let d=today;if(!days.has(ymd(d)))d=addDays(d,-1);
    let streak=0;while(days.has(ymd(d))){streak++;d=addDays(d,-1)}
    const dots=[];for(let i=6;i>=0;i--)dots.push(days.has(ymd(addDays(today,-i))));
    return {week,streak,dots};
  }
  HO.weekStats=stats;
  let cache=null,inflight=null,stale=true;
  HO.on("tracker",()=>{stale=true});HO.on("person",()=>{stale=true});
  function load(){
    if(inflight||!S.person)return;
    const who=S.person;
    inflight=HO.history().then(h=>{cache={who,h}},()=>{cache={who,h:null}}).then(()=>{inflight=null;stale=false;if(S.person===who)renderSide()});
  }
  const ring=(n,g)=>{const r=19,c=2*Math.PI*r,f=Math.min(1,n/g);
    return `<svg class="wkring" viewBox="0 0 48 48" aria-hidden="true"><circle cx="24" cy="24" r="${r}" class="bg"/><circle cx="24" cy="24" r="${r}" class="fg" stroke-dasharray="${(c*f).toFixed(1)} ${c.toFixed(1)}" transform="rotate(-90 24 24)"/><text x="24" y="28.5" text-anchor="middle">${n}</text></svg>`};
  function nextLine(){
    if(running())return S.run.pause
      ?`<button class="wknext hot" data-s="run"><span class="k">Needs you</span><span class="v">Open live run</span></button>`
      :`<button class="wknext" data-s="run"><span class="k">Running now</span><span class="v">Open live run</span></button>`;
    const nx=bestNew()[0];
    return nx?`<button class="wknext" data-wk-one="${esc(nx.url)}" title="Apply to this one"><span class="k">Next</span><span class="v">${esc(nx.firm)}, ${esc(nx.title)}</span></button>`
      :`<button class="wknext" data-s="discover"><span class="k">Nothing queued</span><span class="v">Discover jobs</span></button>`;
  }
  HO.slot("side-card",()=>{
    if(!S.person)return "";
    if(stale||!cache||cache.who!==S.person)load();
    const g=goal(),ok=cache&&cache.who===S.person&&cache.h;
    const st=ok?stats(cache.h,new Date()):null;
    const soon=Array.isArray(HO.data.closingSoon)?HO.data.closingSoon.length:0;
    return `<div class="wk" id="weekCard"><div class="eyebrow">This week</div>
      <div class="wkrow">${st?ring(st.week,g):`<span class="wkring ph"></span>`}
        <div><div class="wkbig">${st?`${st.week} of ${g} sent`:"Loading…"}</div>
        <div class="wksub">${st?(st.streak?`${st.streak}-day streak`:"Start a streak today."):"&nbsp;"}</div></div></div>
      ${st?`<div class="wkdots" aria-hidden="true">${st.dots.map(x=>`<i class="${x?"on":""}"></i>`).join("")}</div>`:""}
      ${nextLine()}
      ${soon?`<button class="wknext" data-s="apps" data-f="closing"><span class="k">${soon} closing this week</span><span class="v">See them</span></button>`:""}</div>`;
  },20);
  HO.slot("settings",()=>`<fieldset id="goalSet"><legend>Weekly goal</legend>
    <label class="themeopt">Applications to send each week <input type="number" id="goalIn" min="1" max="50" step="1" value="${goal()}" style="width:70px"></label>
    <span class="s">1 to 50. Saved for this profile.</span></fieldset>`,20);
  document.addEventListener("click",e=>{  // own attribute: bindActions() binds [data-one] only on a full render
    const b=e.target.closest("[data-wk-one]");if(b&&!running())begin("/api/apply",{urls:[b.dataset.wkOne]})});
  document.addEventListener("change",e=>{
    if(e.target.id!=="goalIn")return;
    const n=Math.max(1,Math.min(50,parseInt(e.target.value,10)||5));
    e.target.value=n;localSet(goalKey(),n);renderSide();
  });
})();
