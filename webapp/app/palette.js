/* Command palette: fast screen, theme, focus and settings actions via Ctrl/Cmd+K. */
(()=>{
const commands=()=>[
  {name:"Go to Overview",keys:"G O",run:()=>go("overview")},
  {name:"Open Applications",keys:"G A",run:()=>go("apps")},
  {name:"Discover jobs",keys:"G D",run:()=>go("discover")},
  {name:"Open Live run",keys:"G R",run:()=>go("run")},
  {name:"Open Profile & answers",keys:"G P",run:()=>go("profile")},
  {name:"Search applications",keys:"/",run:()=>{go("apps");setTimeout(()=>document.getElementById("q")?.focus(),0)}},
  {name:"Toggle focus mode",keys:"F",run:()=>HO.focus?.toggle()},
  {name:"Switch light / dark theme",keys:"T",run:()=>HO.theme?.toggle()},
  {name:"Open Settings",keys:"",run:()=>openSettings()},
];
let dlg,input,chosen=0;
function ensure(){
  if(dlg)return;
  dlg=document.createElement("dialog");dlg.id="commandDlg";dlg.className="command-dialog";dlg.setAttribute("aria-label","Command palette");
  dlg.innerHTML=`<div class="command-search"><span class="command-mark">⌘</span><input id="commandInput" type="search" autocomplete="off" placeholder="Search actions and screens" aria-label="Search commands"><kbd>ESC</kbd></div><div id="commandList" role="listbox" aria-label="Commands"></div><div class="command-foot"><span>Navigate <kbd>↑</kbd><kbd>↓</kbd></span><span>Run <kbd>↵</kbd></span></div>`;
  document.body.appendChild(dlg);input=dlg.querySelector("#commandInput");
  input.addEventListener("input",()=>paint());
  input.addEventListener("keydown",e=>{
    const rows=[...dlg.querySelectorAll("[role=option]")];
    if((e.key==="ArrowDown"||e.key==="ArrowUp")&&rows.length){e.preventDefault();chosen=(chosen+(e.key==="ArrowDown"?1:-1)+rows.length)%rows.length;mark(rows)}
    if(e.key==="Enter"){e.preventDefault();rows[chosen]?.click()}
  });
  dlg.addEventListener("click",e=>{if(e.target===dlg)dlg.close()});
}
function mark(rows){rows.forEach((r,i)=>{r.classList.toggle("active",i===chosen);r.setAttribute("aria-selected",String(i===chosen))})}
function paint(){
  const q=input.value.trim().toLowerCase(),list=commands().filter(c=>(c.name+" "+c.keys).toLowerCase().includes(q));
  chosen=Math.min(chosen,Math.max(0,list.length-1));
  const root=dlg.querySelector("#commandList");
  root.innerHTML=list.length?list.map((c,i)=>`<button type="button" role="option" aria-selected="${i===chosen}" class="command-option${i===chosen?" active":""}" data-command="${i}"><span>${esc(c.name)}</span>${c.keys?`<kbd>${esc(c.keys)}</kbd>`:""}</button>`).join(""):'<p class="command-empty">No matching actions.</p>';
  root.querySelectorAll("[data-command]").forEach(b=>b.onclick=()=>{const c=list[+b.dataset.command];dlg.close();c?.run()});
}
function open(){ensure();input.value="";chosen=0;paint();if(!dlg.open)dlg.showModal();input.focus()}
HO.palette={open};
document.addEventListener("keydown",e=>{
  if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="k"){
    e.preventDefault();e.stopImmediatePropagation();open();
  }
});
})();
