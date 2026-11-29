/* R24: a small recent picture of the browser page in Live run, for when the Chromium window is hidden.
   The picture comes from the run itself (live_thumb.py), taken just before every pause. Per-browser toggle in Settings. */
(()=>{
const on=()=>localGet("live_thumb")!=="0";
const T={url:null,info:null,person:null,timer:null,busy:false};
const hdr=()=>({"X-Token":TOKEN});
const q=()=>"person="+encodeURIComponent(S.person||"");
const running=()=>!!(S.run&&!S.run.done&&S.run.kind!=="find");
function drop(){if(T.url){URL.revokeObjectURL(T.url);T.url=null}T.info=null}
async function refresh(){
  if(T.busy||!on()||!running()||document.hidden){return}
  T.busy=true;const who=S.person;
  try{
    if(T.person!==who){drop();T.person=who}
    const ri=await fetch("/api/live-thumb?info=1&"+q(),{headers:hdr()});
    const info=ri.ok?await ri.json():null;
    if(who!==S.person)return;
    if(!info||!info.run||(!info.t)){drop();paint();return}
    T.info=info;
    if(info.hidden){if(T.url){URL.revokeObjectURL(T.url);T.url=null}}
    else{
      const r=await fetch("/api/live-thumb?t="+Date.now()+"&"+q(),{headers:hdr(),cache:"no-store"});
      if(r.ok){const b=await r.blob();if(who!==S.person)return;const old=T.url;T.url=URL.createObjectURL(b);if(old)URL.revokeObjectURL(old)}
    }
    paint();
  }catch(e){}finally{T.busy=false}
}
function body(big){
  if(T.info&&T.info.hidden)return `<p class="thumb-hidden">Hidden while a password box is on the page.</p>`;
  if(!T.url)return "";
  return `<img src="${T.url}" alt="Latest picture of the browser page${T.info&&T.info.url_host?" at "+esc(T.info.url_host):""}"${big?"":' class="thumb-img"'}>`;
}
function paint(){
  const c=document.getElementById("liveThumb");
  if(!c)return;
  const html=body(false);
  c.hidden=!html;
  if(!html){c.innerHTML="";return}
  const ago=T.info&&T.info.t?Math.max(0,Math.round(Date.now()/1000-T.info.t)):null;
  c.innerHTML=`<div class="thumb-head"><span class="eyebrow">Browser, last seen${T.info&&T.info.url_host?" on "+esc(T.info.url_host):""}</span><span class="s">${ago===null?"":ago<10?"just now":ago<90?ago+" s ago":Math.round(ago/60)+" min ago"}</span></div>
    ${T.url&&!(T.info&&T.info.hidden)?`<button type="button" class="thumb-open" aria-label="Show the browser picture larger">${html}</button>`:html}`;
  const b=c.querySelector(".thumb-open");if(b)b.onclick=big;
}
function big(){
  if(!T.url)return;
  let d=document.getElementById("thumbDlg");
  if(!d){d=document.createElement("dialog");d.id="thumbDlg";d.className="thumb-dialog";d.setAttribute("aria-label","Browser picture");document.body.appendChild(d)}
  d.innerHTML=`<img src="${T.url}" alt="Larger picture of the browser page"><div class="row"><button class="btn" type="button" id="thumbClose">Close</button></div>`;
  d.querySelector("#thumbClose").onclick=()=>d.close();
  d.onclick=e=>{if(e.target===d)d.close()};
  d.showModal();
}
HO.on("render",screen=>{
  document.getElementById("liveThumb")?.remove();
  if(screen!=="run"||!running()||!on())return;
  const anchor=document.getElementById("runConsole")||document.querySelector("#view .hero");if(!anchor)return;
  const c=document.createElement("section");c.id="liveThumb";c.className="panel live-thumb";c.hidden=true;c.setAttribute("aria-label","Live picture of the browser");
  anchor.after(c);paint();refresh();
});
if(!T.timer)T.timer=setInterval(()=>{if(document.getElementById("liveThumb"))refresh()},5000);
HO.on("person",()=>{drop();T.person=null});
HO.slot("settings",()=>`<fieldset><legend>Live picture</legend><label class="themeopt"><input type="checkbox" id="liveThumbOn" ${on()?"checked":""}> Show a live picture of the browser</label><span class="s">In Live run, so you can see the page when Chrome is behind other windows. Saved in this browser. The profile key live_thumbnail controls whether the run takes pictures.</span></fieldset>`,45);
HO.on("settings-open",()=>{const c=document.getElementById("liveThumbOn");if(c)c.onchange=()=>{localSet("live_thumb",c.checked?"1":"0");if(!c.checked){document.getElementById("liveThumb")?.remove();drop()}}});
})();
