/* views (T39): saved filters on Applications. A view = {name, filter, q, sort}, plus ats (T50) / loc when a job system or location is picked. Browser only: kept in localStorage
   per person (aa_views_<person>), plus the last filter, search and sort (aa_last_<person>). */
(function(){
  const MAX=12,NAME_MAX=40;
  const PRESETS=[{name:"Front office to apply",filter:"new",q:"",sort:"desk"},
    {name:"Needs a hand",filter:"attn",q:"",sort:"found"},{name:"Sent",filter:"submitted",q:"",sort:"found"}];
  const SORTS=["found","desk","firm","status","ats"];
  let saving=false,err="",restoredFor=null;

  const withAts=a=>typeof a==="string"&&a?{ats:a}:{};   // T50: stored only when picked, so older views are unchanged
  const withLoc=l=>typeof l==="string"&&l?{loc:l}:{};   // the location filter, the same way
  const withTags=v=>({...(typeof v.cy==="string"&&v.cy?{cy:v.cy}:{}),...(v.nospon===true?{nospon:true}:{})});   // jobtags.js: class year / hide no-sponsorship, only when set
  const read=k=>{try{return JSON.parse(localGet(k+"_"+S.person))}catch(e){return null}};
  const write=(k,v)=>{try{localSet(k+"_"+S.person,JSON.stringify(v))}catch(e){}};
  const clean=v=>v&&typeof v.name==="string"&&v.name.trim()&&typeof v.filter==="string"?
    {name:v.name.trim().slice(0,NAME_MAX),filter:v.filter,q:typeof v.q==="string"?v.q:"",sort:SORTS.includes(v.sort)?v.sort:"found",...withAts(v.ats),...withLoc(v.loc),...withTags(v)}:null;
  function list(){
    const raw=read("views");
    if(!Array.isArray(raw))return PRESETS.map(v=>({...v}));   // nothing saved yet (or bad JSON): the starter views
    return raw.map(clean).filter(Boolean).slice(0,MAX);
  }
  const same=v=>S.filter===v.filter&&S.q===v.q&&S.sort===v.sort&&(v.ats||"")===S.ats&&(v.loc||"")===(S.loc||"")&&(v.cy||"")===(S.cy||"")&&!!v.nospon===!!S.nospon;
  function apply(v){
    S.filter=tabs().some(t=>t[0]===v.filter)?v.filter:"active";S.q=v.q;S.sort=v.sort;S.ats=v.ats||"";S.loc=v.loc||"";S.cy=v.cy||undefined;S.nospon=!!v.nospon;
    const qi=document.getElementById("q");if(qi)qi.value=S.q;
    S.screen="apps";render();
  }

  HO.slot("apps-above-table",()=>{
    const vs=list();
    const chips=vs.map((v,i)=>`<span class="vchip ${same(v)?"on":""}"><button type="button" class="vc" data-vi="${i}" ${same(v)?'aria-pressed="true"':'aria-pressed="false"'}>${esc(v.name)}</button>`
      +`<button type="button" class="vx" data-vdel="${i}" aria-label="Remove view ${esc(v.name)}" title="Remove">×</button></span>`).join("");
    const add=saving?`<form class="vform" id="vForm"><input id="vName" maxlength="${NAME_MAX}" placeholder="Name this view" aria-label="View name" autocomplete="off">
        <button class="btn small primary" type="submit">Save</button><button class="btn small" type="button" id="vCancel">Cancel</button>${err?`<span class="verr" role="alert">${esc(err)}</span>`:""}</form>`
      :vs.length>=MAX?`<span class="s vmax">12 views is the most</span>`
      :`<button type="button" class="vadd" id="vAdd" title="Saved in this browser only. Each computer keeps its own views.">+ Save this view</button>`;
    return `<div class="views" aria-label="Saved views">${chips}${add}</div>`;
  },10);

  function saveList(vs){write("views",vs)}
  HO.on("render",screen=>{
    if(S.person&&restoredFor===S.person){const last={v:2,filter:S.filter,q:S.q,sort:S.sort,...withAts(S.ats),...withLoc(S.loc),...withTags({cy:S.cy,nospon:S.nospon})};
      if(JSON.stringify(last)!==JSON.stringify(read("last")))write("last",last)}
    if(screen!=="apps")return;
    document.querySelectorAll(".vc").forEach(b=>b.onclick=()=>apply(list()[+b.dataset.vi]));
    document.querySelectorAll(".vx").forEach(b=>b.onclick=()=>{const vs=list();vs.splice(+b.dataset.vdel,1);saveList(vs);render()});
    const add=document.getElementById("vAdd");
    if(add)add.onclick=()=>{saving=true;err="";render()};
    const f=document.getElementById("vForm");
    if(f){
      const inp=document.getElementById("vName");inp.focus();
      document.getElementById("vCancel").onclick=()=>{saving=false;err="";render()};
      inp.onkeydown=e=>{if(e.key==="Escape"){saving=false;err="";render()}};
      f.onsubmit=e=>{e.preventDefault();
        const name=inp.value.trim(),vs=list();
        if(!name){err="Give it a name.";return render()}
        if(vs.length>=MAX){err="12 views is the most.";return render()}
        if(vs.some(v=>v.name.toLowerCase()===name.toLowerCase())){err="You already have a view with that name.";return render()}
        saveList([...vs,{name:name.slice(0,NAME_MAX),filter:S.filter,q:S.q,sort:S.sort,...withAts(S.ats),...withLoc(S.loc),...withTags({cy:S.cy,nospon:S.nospon})}]);saving=false;err="";render();
      };
    }
  });
  /* the last filter, search and sort come back when the page loads or the person changes */
  HO.on("person",n=>{
    saving=false;err="";restoredFor=n;S.ats="";S.loc="";S.cy=undefined;S.nospon=false;S.filter="active";S.q="";S.sort="found";
    const l=read("last");
    if(l&&typeof l==="object"){
      if(typeof l.filter==="string"&&tabs().some(t=>t[0]===l.filter))S.filter=l.filter==="all"&&l.v!==2?"active":l.filter; /* before v:2, "all" was the old default, not a choice */
      if(typeof l.q==="string")S.q=l.q;
      if(SORTS.includes(l.sort))S.sort=l.sort;
      if(typeof l.ats==="string")S.ats=l.ats;
      if(typeof l.loc==="string")S.loc=l.loc;
      if(typeof l.cy==="string"&&l.cy)S.cy=l.cy;
      if(l.nospon===true)S.nospon=true;
    }
    const qi=document.getElementById("q");if(qi)qi.value=S.q;  /* always redraw: no saved state = the defaults */
    render();
  });
})();
