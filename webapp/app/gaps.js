/* R8: before a batch, name the blank profile keys the next jobs' forms usually ask for. Names only, never values.
   Never blocks a run: it is a note next to the Apply buttons with a link to Profile. */
(()=>{
let gaps=null,forPerson=null,sig="",at=0,loading=false;
const newCount=()=>(S.rows||[]).filter(r=>r.status==="new").length;
async function load(force){
  const person=S.person,s=`${person}|${newCount()}`;
  if(loading||(!force&&s===sig&&Date.now()-at<60000))return;
  loading=true;sig=s;at=Date.now();
  try{const g=await api("/api/profile-gaps");if(person===S.person){gaps=g;forPerson=person;if(S.screen==="apps")render()}}
  catch(e){gaps=null}
  finally{loading=false}
}
const label=k=>k.replace(/_path$/,"").replace(/_/g," ");
HO.slot("apps-actions",()=>{
  if(!gaps||forPerson!==S.person||!gaps.keys.length||!newCount())return "";
  const n=gaps.keys.length,shown=gaps.keys.slice(0,6).map(k=>`<code>${esc(label(k))}</code>`).join(", ")+(n>6?` and ${n-6} more`:"");
  return `<div class="gaps-note" role="note"><span>${n} field${n===1?"":"s"} the next jobs usually ask for ${n===1?"is":"are"} blank: ${shown}.</span><button class="btn small" type="button" data-gaps-fix>Fix in Profile</button></div>`;
},30);
HO.on("tracker",()=>load(false));
HO.on("person",()=>{gaps=null;forPerson=null;sig="";load(true)});
document.addEventListener("click",e=>{if(e.target.closest&&e.target.closest("[data-gaps-fix]")){S.ptab="basics";go("profile")}});
})();
