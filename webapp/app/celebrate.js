/* Celebrations (chunk B): confetti the first time an application is really sent, toasts at 10, 25 and 50. */
(function(){
const reduced=()=>matchMedia("(prefers-reduced-motion:reduce)").matches;
const on=()=>localGet("celebrate")!=="off";

function toastMsg(text){
  document.querySelectorAll(".celebrate-toast").forEach(e=>e.remove());
  const t=document.createElement("div");t.className="celebrate-toast";t.setAttribute("role","status");t.textContent=text;
  document.body.appendChild(t);
  requestAnimationFrame(()=>requestAnimationFrame(()=>t.classList.add("show")));
  setTimeout(()=>{t.classList.remove("show");setTimeout(()=>t.remove(),400)},5000);
}

function confetti(){
  if(reduced())return;
  const c=document.createElement("canvas");c.id="confetti";c.setAttribute("aria-hidden","true");
  const dpr=window.devicePixelRatio||1,W=innerWidth,H=innerHeight;
  c.width=W*dpr;c.height=H*dpr;document.body.appendChild(c);
  const g=c.getContext("2d");g.scale(dpr,dpr);
  const cs=getComputedStyle(document.documentElement);
  const cols=["--accent","--ok","--info","--warn"].map(v=>cs.getPropertyValue(v).trim()||"#e2706a");
  const ps=Array.from({length:120},(_,i)=>({x:W/2+(Math.random()-.5)*W*.3,y:H*.55,vx:(Math.random()-.5)*14,vy:-(6+Math.random()*12),
    s:5+Math.random()*6,r:Math.random()*6,vr:(Math.random()-.5)*.4,c:cols[i%cols.length]}));
  const t0=performance.now(),DUR=2500;
  (function frame(now){
    const t=now-t0;
    if(t>=DUR){c.remove();return}
    g.clearRect(0,0,W,H);g.globalAlpha=Math.min(1,(DUR-t)/600);
    for(const p of ps){p.vy+=.35;p.vx*=.99;p.x+=p.vx;p.y+=p.vy;p.r+=p.vr;
      g.save();g.translate(p.x,p.y);g.rotate(p.r);g.fillStyle=p.c;g.fillRect(-p.s/2,-p.s/3,p.s,p.s*.6);g.restore()}
    requestAnimationFrame(frame);
  })(t0);
}

function check(){
  if(!on()||!S.person)return;
  const person=S.person,flag="celebrated_"+person;
  HO.history().then(h=>{
    if(S.person!==person||!on())return;
    let fired=false;
    if(h.first_sent&&daysAgo(h.first_sent)<=3&&!localGet(flag)){
      localSet(flag,"1");fired=true;
      toastMsg("First application sent. That's a big one.");confetti();
    }
    if(!h.first_sent)return;  // no real send seen yet (imported and older jobs don't count)
    const n=Object.values(h.jobs||{}).filter(j=>j.sent&&!j.approx).length;
    const hit=[10,25,50].filter(m=>n>=m&&!localGet(`milestone_${person}_${m}`));
    hit.forEach(m=>localSet(`milestone_${person}_${m}`,"1"));
    if(hit.length&&!fired)toastMsg(`${hit[hit.length-1]} applications sent. Keep going.`);
  }).catch(()=>{});
}
HO.on("tracker",(prev,rows)=>{if(rows&&rows.length)check()});

HO.slot("settings",()=>`<fieldset><legend>Celebrations</legend><label style="display:flex;gap:10px;align-items:center"><input type="checkbox" id="setCelebrate" ${on()?"checked":""}>Confetti and a note when your first application goes out, and at 10, 25 and 50.</label></fieldset>`,40);
HO.on("settings-open",()=>{const b=document.getElementById("setCelebrate");if(b)b.onchange=()=>localSet("celebrate",b.checked?"on":"off")});
})();
