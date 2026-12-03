/* T38: firm logos. A letter tile on every job row (drawn here, no network). With "Firm logos" turned on in
   Settings, the firm's own site icon is fetched by the local server (GET /api/logo) and shown on the tile.
   The page never contacts a website itself, and asks for each firm once per page load. */
(()=>{
const KEY="logos";                       // localStorage aa_logos = "0" only when icons are off
const COLORS=8;
// New browsers fetch firm site icons by default. An explicit "0" in Settings keeps them off.
const on=()=>{try{return localGet(KEY)!=="0"}catch(e){return true}};
const words=n=>(String(n||"").match(/[\p{L}\p{N}]+/gu)||[]).filter(w=>!/^(of|the|and|inc|llc|co)$/i.test(w));
/* "Goldman Sachs" -> GS, "Truist" -> T */
const monogram=n=>{const w=words(n);return w.length?(w.length>1?w[0][0]+w[1][0]:w[0][0]).toUpperCase():"#"};
/* the same firm always gets the same one of 8 colors (djb2 over the letters and digits) */
const colorOf=n=>{let h=5381;for(const c of String(n||"").toLowerCase().replace(/[^\p{L}\p{N}]/gu,""))h=((h*33)^c.codePointAt(0))>>>0;return h%COLORS+1};
HO.logos={monogram,colorOf,on,refresh:()=>want()};

/* got: absent = not asked yet, null = queued or downloading, "" = this firm has no icon, else an object URL */
const got=new Map();
const queue=[];let busy=0;
const paint=t=>{
  const url=got.get(t.dataset.firm);
  if(!url||!on()||t.querySelector("img"))return;
  const im=new Image();im.alt="";im.decoding="async";
  im.onerror=()=>{im.remove();got.set(t.dataset.firm,"")};   // a broken icon: the letter tile stays
  im.src=url;t.appendChild(im);
};
const paintAll=f=>document.querySelectorAll(".flogo[data-firm]").forEach(t=>{if(!f||t.dataset.firm===f)paint(t)});
const fetchOne=async f=>{
  try{
    const r=await fetch(`/api/logo?firm=${encodeURIComponent(f)}&person=${encodeURIComponent(S.person||"")}&token=${TOKEN}&fetch=1`);
    got.set(f,r.ok&&/^image\//.test(r.headers.get("content-type")||"")?URL.createObjectURL(await r.blob()):"");
  }catch(e){got.set(f,"")}
  paintAll(f);
};
const stop=()=>{queue.length=0;for(const[k,v]of[...got])if(v===null)got.delete(k)};
const pump=()=>{
  while(busy<4&&queue.length){
    if(!on()){stop();return}              // turned off: no more requests
    const f=queue.shift();busy++;
    fetchOne(f).finally(()=>{busy--;pump()});
  }
};
const want=()=>{
  if(!on())return;
  document.querySelectorAll(".flogo[data-firm]").forEach(t=>{
    const f=t.dataset.firm;
    if(!got.has(f)){got.set(f,null);queue.push(f)}else paint(t);
  });
  pump();
};
HO.slot("row-lead",({row})=>{
  const f=(row.firm||"").trim();if(!f)return"";
  return `<span class="flogo c${colorOf(f)}" data-firm="${esc(f)}" aria-hidden="true">${esc(monogram(f))}</span>`;
},10);
HO.on("render",want);
let sawPerson=false,activePerson=null;
HO.on("person",person=>{
  // Startup may emit the selected person after the first render already started
  // icon requests. Keep those results; only a later profile switch can retry misses.
  if(!sawPerson){sawPerson=true;activePerson=person;return}
  if(person===activePerson)return;
  activePerson=person;
  for(const[k,v]of[...got])if(v==="")got.delete(k);  // another tracker may know the firm's site
});
HO.slot("settings",()=>`<fieldset><legend>Firm logos</legend>
  <label class="logoopt"><input type="checkbox" id="logosOpt" ${on()?"checked":""}> Show each firm's own site icon</label>
  <p class="s">On by default. HandsOff downloads each firm's own site icon from that firm's website when available. Only the firm's web address is contacted; nothing about you is sent. A letter tile stays in place when no icon is found.</p></fieldset>`,40);
HO.on("settings-open",()=>{const c=document.getElementById("logosOpt");if(!c)return;
  c.onchange=()=>{localSet(KEY,c.checked?"1":"0");if(c.checked)want();else stop();
    document.querySelectorAll(".flogo img").forEach(i=>i.remove());if(!c.checked)render()}});
})();
