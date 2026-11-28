/* Desktop alerts (T40). Types: pause, run-end, attn (part of run-end text), deadline (used by chunk F).
   Prefs live in localStorage aa_alerts; every type is on unless switched off. */
const ALERT_TYPES=[["pause","Needs you","When a run stops and waits for you"],
  ["run-end","Run finished","When a run or search ends"],
  ["attn","Needs a hand after a run","Say how many jobs need a hand in the finished-run alert"],
  ["deadline","Closing soon","When a job you haven't applied to is about to close"]];
function alertPrefs(){let o={};try{o=JSON.parse(localGet("alerts")||"{}")||{}}catch(e){}
  return Object.fromEntries(ALERT_TYPES.map(([k])=>[k,o[k]!==false]))}
function alertPermission(){return"Notification" in window?Notification.permission:"unsupported"}
function alertUser(p){
  document.title="● Needs you · HandsOff";
  HO.notify("pause","HandsOff needs you",KIND[p.kind]?.title||"The run is waiting for you",{screen:"run"});
}
function showAlert(type,title,body,opts){
  if(!alertPrefs()[type])return;
  const away=document.hidden||!document.hasFocus();
  if(away&&alertPermission()==="granted"){
    try{const n=new Notification(title,{body,icon:"/favicon.png",tag:type+":"+(S.person||"")});
      n.onclick=()=>{try{window.focus();n.close()}catch(e){}
        if(opts&&opts.screen){if(opts.filter)S.filter=opts.filter;go(opts.screen)}};
    }catch(e){}
  }
  if(!document.hidden)toast(body?`${title}: ${body}`:title);
}
function runEndText(R){
  const who=label(me());
  if(R.kind==="find")return {title:"Search finished",body:`${who?"For "+who+". ":""}New jobs are on Discover jobs.`,screen:"discover"};
  const res=R.results||[],attn=res.filter(x=>ATTN.includes(x.status)).length,done=res.length-attn;
  const showAttn=alertPrefs().attn&&attn>0;
  const parts=[];if(done||!showAttn)parts.push(`${done} done`);
  if(showAttn)parts.push(`${attn} ${attn===1?"needs":"need"} a hand`);
  return {title:"Run finished",body:`${who?"For "+who+": ":""}${parts.join(", ")}.`,
    screen:"apps",filter:showAttn?"attn":undefined};
}
function notify(title,body){showAlert("pause",title,body)}  /* old name, kept for anything still calling it */
/* the page's core still calls HO.notify("run-end") with no options when the tab is hidden; the run-end event below replaces that call */
HO.notify=(type,title,body,opts)=>{if(type==="run-end"&&!opts)return;showAlert(type,title,body,opts)};
/* a replayed old "end" (page reload) must not alert: only an end from the last 20 seconds counts */
let lastEnd=null;
HO.on("run-event",e=>{if(e.type==="end")lastEnd=e});
HO.on("run-end",R=>{
  const t=lastEnd&&/^(\d+):(\d+):(\d+)$/.exec(lastEnd.t||"");
  if(t){const now=new Date(),sec=now.getHours()*3600+now.getMinutes()*60+now.getSeconds(),then=+t[1]*3600+ +t[2]*60+ +t[3];
    const d=(sec-then+86400)%86400;if(Math.min(d,86400-d)>20)return}  // either side: the server clock may be a second ahead
  const x=runEndText(R);
  HO.notify("run-end",x.title,x.body,{screen:x.screen,filter:x.filter});
});
HO.slot("settings",()=>{
  const p=alertPrefs(),perm=alertPermission();
  const top=perm==="granted"?`<p class="s">Alerts are on. They show when this window is in the background.</p>`
    :perm==="denied"?`<p class="s">Alerts are blocked. Allow them for 127.0.0.1 in your browser's site settings.</p>`
    :perm==="unsupported"?`<p class="s">This browser can't show alerts. The tab title still flashes when a run needs you.</p>`
    :`<p class="s">Alerts are off.</p><button class="btn" type="button" id="alertOn">Turn on</button>`;
  return `<fieldset id="alertsSet"><legend>Desktop alerts</legend>${top}
    ${ALERT_TYPES.map(([k,l,d])=>`<label class="alrt"><input type="checkbox" data-alert="${k}" ${p[k]?"checked":""}><span>${esc(l)}<span class="s">${esc(d)}</span></span></label>`).join("")}</fieldset>`;
},40);
document.addEventListener("change",e=>{
  const c=e.target.closest&&e.target.closest("[data-alert]");if(!c)return;
  const p=alertPrefs();p[c.dataset.alert]=c.checked;localSet("alerts",JSON.stringify(p));
});
async function askAlerts(){
  if(!("Notification" in window)){toast("This browser can't show alerts.",true);return false}
  const r=await Notification.requestPermission();
  toast(r==="granted"?"Alerts on. You'll get one when a run needs you.":"Alerts are blocked in browser settings.",r!=="granted");
  return r;
}
document.addEventListener("click",async e=>{
  if(e.target.closest&&e.target.closest("#alertOn")){await askAlerts();$("#settingsBody").innerHTML=HO.fill("settings")}
});
document.addEventListener("DOMContentLoaded",()=>{$("#notify").onclick=async()=>{
  if(alertPermission()==="default"&&!await askAlerts())return;
  openSettings();const f=$("#alertsSet");f&&f.scrollIntoView({block:"nearest"});
};});
