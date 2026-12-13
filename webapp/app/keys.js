/* Keyboard shortcuts (chunk G, T42). Registers with HO; the only work at load is adding one key listener.
   Other features add their own keys with HO.key(combo, label, fn, {group}); the sheet (?) lists them all.
   Keys do nothing while typing, with a dialog open (except Esc, which closes it), or with Ctrl / Alt / Meta held. */
(function(){
  const K={url:"",pending:"",timer:0};
  const ROW="#view tbody tr";
  const rowUrl=tr=>{const b=tr.querySelector("[data-int]");return b?b.dataset.int:""};
  const rows=()=>[...document.querySelectorAll(ROW)].filter(tr=>rowUrl(tr));
  const focused=()=>rows().find(tr=>rowUrl(tr)===K.url)||null;
  function paint(){
    document.querySelectorAll("tr.kfocus").forEach(tr=>{tr.classList.remove("kfocus");tr.removeAttribute("aria-selected")});
    const tr=K.url&&focused();if(tr){tr.classList.add("kfocus");tr.setAttribute("aria-selected","true")}
  }
  function move(step){
    const list=rows();if(!list.length)return;
    const i=list.findIndex(tr=>rowUrl(tr)===K.url);
    const n=i<0?(step>0?0:list.length-1):Math.min(list.length-1,Math.max(0,i+step));
    K.url=rowUrl(list[n]);paint();list[n].scrollIntoView({block:"nearest"});
  }
  const onRow=fn=>()=>{const tr=focused();if(tr)fn(tr)};
  const click=sel=>tr=>{const b=tr.querySelector(sel);if(b&&!b.disabled)b.click()};
  const goTo=s=>()=>go(s);
  /* number keys pick a tab by its key, so approval mode and extra tabs don't shift them */
  const TAB_KEYS=["active","all","new","reviewed","submitted","interviewing","attn","skipped"];
  const tab=n=>()=>{const k=TAB_KEYS[n-1],t=k&&document.querySelector(`#view .tabsbar .tab[data-f="${k}"]`);if(t)t.click()};
  const openPosting=tr=>{const a=tr.querySelector('a[target="_blank"]');if(a)window.open(a.href,"_blank","noopener")};

  /* built-in keys; fn null = listed in the sheet only (handled elsewhere) */
  const BUILT=[
    ["?","Show this sheet","General",()=>openSheet()],
    ["/","Search jobs","General",()=>{const q=document.getElementById("q");if(q)q.focus()}],
    ["Ctrl/Cmd+K","Open command palette","General",null],
    ["t","Light or dark main area","General",()=>{if(HO.theme&&HO.theme.toggle)HO.theme.toggle()}],
    ["Esc","Close menus and dialogs, clear the row","General",null],
    ["g o","Overview","Go to",goTo("overview")],
    ["g a","Applications","Go to",goTo("apps")],
    ["g d","Discover jobs","Go to",goTo("discover")],
    ["g r","Live run","Go to",goTo("run")],
    ["g p","Profile","Go to",goTo("profile")],
    ["j","Next job","Jobs",()=>move(1)],
    ["k","Previous job","Jobs",()=>move(-1)],
    ["x","Tick or untick the job","Jobs",onRow(click("input[data-u]"))],
    ["o","Open the posting","Jobs",onRow(openPosting)],
    ["Enter","Open the posting","Jobs",null],
    ["m","Open the job's menu","Jobs",onRow(tr=>{const d=tr.querySelector("details.more");if(d)d.open=!d.open})],
    ["n","Add or edit the note","Jobs",onRow(click("button[data-note]"))],
    ["i","Mark or unmark interviewing","Jobs",onRow(click("button[data-int]"))],
    ["1-8","Switch tab (Active, All, To apply, ...)","Jobs",null],
    ["c","Continue a paused run","Run",()=>{const b=document.getElementById("cont");if(b&&!b.disabled)b.click()}],
  ];
  for(let n=1;n<=TAB_KEYS.length;n++)BUILT.push([String(n),"","Jobs",tab(n),true]);  // hidden from the sheet, covered by "1-8"
  const entries=()=>BUILT.filter(b=>b[3]).map(b=>({combo:b[0],fn:b[3]}))
    .concat((HO.keys||[]).map(k=>({combo:k.combo,fn:k.fn})));

  const typing=t=>{if(!t||!t.tagName)return false;const n=t.tagName;
    if(t.closest&&t.closest("dialog:not([open])"))return false;   // a box in a dialog just closed can keep focus for a moment
    if(n==="TEXTAREA"||n==="SELECT"||t.isContentEditable)return true;
    return n==="INPUT"&&!/^(checkbox|radio|button|submit|reset|range|color|file)$/i.test(t.type||"text")};
  const reset=()=>{K.pending="";clearTimeout(K.timer)};

  function onKey(e){
    if(e.defaultPrevented||e.isComposing)return;
    if(e.key==="Escape"){
      reset();
      if(!document.querySelector("dialog[open]")){K.url="";paint();document.querySelectorAll("details[open]").forEach(d=>d.open=false)}
      return;
    }
    if(e.ctrlKey||e.altKey||e.metaKey)return;
    if(typing(e.target)||document.querySelector("dialog[open]"))return;
    const interactive=e.target.closest&&e.target.closest("a,button,summary,details");
    if(e.key==="Enter"){
      if(interactive)return;
      const tr=focused();if(tr){e.preventDefault();openPosting(tr)}
      return;
    }
    if(e.key.length!==1)return;
    if(e.repeat&&e.key!=="j"&&e.key!=="k")return;
    const list=entries();
    let seq=K.pending?K.pending+" "+e.key:e.key;
    let hit=list.find(x=>x.combo===seq),more=list.some(x=>x.combo.startsWith(seq+" "));
    if(!hit&&!more&&K.pending){seq=e.key;hit=list.find(x=>x.combo===seq);more=list.some(x=>x.combo.startsWith(seq+" "))}
    reset();
    if(hit){e.preventDefault();try{hit.fn(e)}catch(err){console.error("key",seq,err)}return}
    if(more){e.preventDefault();K.pending=seq;K.timer=setTimeout(reset,1200)}
  }
  document.addEventListener("keydown",onKey);

  /* the sheet: built when opened, so it always lists what is registered right now */
  const esc=s=>String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const keycaps=c=>c.split(" ").map(p=>`<kbd class="kkey">${esc(p)}</kbd>`).join('<span class="kthen">then</span>');
  function openSheet(){
    const groups={};
    BUILT.filter(b=>!b[4]).forEach(b=>(groups[b[2]]||(groups[b[2]]=[])).push([b[0],b[1]]));
    (HO.keys||[]).forEach(k=>(groups[k.group||"More"]||(groups[k.group||"More"]=[])).push([k.combo,k.label]));
    const html=Object.entries(groups).map(([g,list])=>`<section class="kgroup"><h3>${esc(g)}</h3><dl>${
      list.map(([c,l])=>`<div><dt>${keycaps(c)}</dt><dd>${esc(l)}</dd></div>`).join("")}</dl></section>`).join("");
    let d=document.getElementById("keysDlg");
    if(!d){
      d=document.createElement("dialog");d.className="note wide";d.id="keysDlg";d.setAttribute("aria-labelledby","keysTitle");
      d.innerHTML=`<h2 id="keysTitle">Keyboard shortcuts</h2><div class="s">They do nothing while you type in a box.</div>
        <div id="keysBody"></div><div class="row" style="margin-top:16px"><button class="btn primary" id="keysClose">Close</button></div>`;
      document.body.appendChild(d);
      d.querySelector("#keysClose").onclick=()=>d.close();
    }
    d.querySelector("#keysBody").innerHTML=html;
    if(!d.open)d.showModal();
  }

  /* keep the focused job through re-renders and clear it when the person changes */
  HO.on("render",()=>{paint();const b=document.getElementById("keysOpen");if(b)b.onclick=openSheet});
  HO.on("person",()=>{K.url="";paint()});
  HO.slot("help",()=>`<div class="panel">${typeof HowItWorks!=="undefined"?HowItWorks.icon("keys"):""}<h3>Keyboard shortcuts</h3>
    <p class="sub">Press <kbd class="kkey">?</kbd> anywhere to see every shortcut. Use <kbd class="kkey">j</kbd> and <kbd class="kkey">k</kbd> to move through jobs, and <kbd class="kkey">g</kbd> then a letter to go to a screen.</p>
    <div class="row"><button class="btn" id="keysOpen">Show shortcuts</button></div></div>`);
})();
