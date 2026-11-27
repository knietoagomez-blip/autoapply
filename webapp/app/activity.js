/* Local activity pulse: timestamp the last tracker change or meaningful run event for this profile. */
(()=>{
const key=()=>"activity_"+(S.person||"none");let label="Tracker ready",last=0;
const save=(what)=>{last=Date.now();label=what;localSet(key(),JSON.stringify({at:last,label}));paint()};
function paint(){
  const el=document.getElementById("activityText");if(!el)return;
  let x;try{x=JSON.parse(localGet(key())||"null")}catch(e){}
  if(x&&x.at){last=x.at;label=x.label||"Updated"}
  const mins=Math.max(0,Math.floor((Date.now()-last)/60000));
  const when=mins<1?"just now":mins<60?`${mins}m ago`:`${Math.floor(mins/60)}h ago`;
  el.innerHTML=`<i></i><span><b>${esc(label)}</b><small>${last?when:"ready"}</small></span>`;
}
document.addEventListener("DOMContentLoaded",()=>{
  const top=document.querySelector(".top"),crumb=document.getElementById("crumb");
  if(top&&crumb&&!document.getElementById("activityText")){const el=document.createElement("div");el.id="activityText";el.className="activity-pulse";crumb.after(el)}
  paint();setInterval(paint,60000);
});
HO.on("tracker",(prev,rows)=>{
  if(!S.person)return;
  const changed=Array.isArray(prev)&&prev.some(a=>rows?.find(b=>b.url===a.url)?.status!==a.status);
  if(changed)save("Tracker updated");else if(!localGet(key()))save("Tracker loaded");else paint();
});
HO.on("run-event",e=>{
  if(!e)return;
  if(e.type==="pause")save("Waiting for you");
  else if(e.type==="resume")save("Run resumed");
  else if(e.type==="result")save("Application step finished");
  else if(e.type==="job")save("Working on a job");
  else if(e.type==="end")save("Run finished");
});
HO.on("run-end",()=>save("Run finished"));
HO.on("person",paint);
})();
