/* T5 (Dec 3): HandsOff-styled dropdown lists. The closed control is still the page's own <select> (styled by
   .sel), so labels, forms, saved values and every existing handler keep working; only the list that opens is
   ours instead of the operating system's menu. Choosing sets select.value and fires input + change, the same
   events a native pick fires. Mouse: press on a select opens it. Keyboard: Space, Enter, Alt+Down or F4 opens;
   arrows, Home, End, Page Up / Down, typing a few letters, Enter picks, Escape or Tab closes. Arrow keys on a
   closed select still change it the native way. A select with `multiple`, a size over 1 or data-native keeps
   the native list. The list is a popover (top layer) placed inside an open dialog when there is one, so it shows above it and isn't inert. */
(()=>{
let cur=null;  // {sel, menu, items, at, typed, typedAt}
const usable=s=>s instanceof HTMLSelectElement&&!s.multiple&&!(s.size>1)&&!s.disabled&&!s.hasAttribute("data-native")&&!s.closest("[data-native]");
const opts=s=>[...s.options];

function close(focus=true){
  if(!cur)return;const {sel,menu}=cur;cur=null;
  try{menu.hidePopover?.()}catch(e){}
  menu.remove();sel.removeAttribute("aria-expanded");
  removeEventListener("resize",onAway,true);removeEventListener("scroll",onAway,true);
  if(focus&&sel.isConnected)sel.focus({preventScroll:true});
}
const onAway=e=>{if(cur&&!(e.target instanceof Node&&cur.menu.contains(e.target)))close(false)};

function choose(i){
  if(!cur)return;const {sel}=cur,o=cur.items[i]?.opt;if(!o||o.disabled)return;
  const changed=sel.selectedIndex!==o.index;
  close();
  if(changed){sel.selectedIndex=o.index;sel.dispatchEvent(new Event("input",{bubbles:true}));sel.dispatchEvent(new Event("change",{bubbles:true}))}
}
function mark(i,scroll=true){
  if(!cur)return;const n=cur.items.length;if(!n)return;
  i=Math.max(0,Math.min(n-1,i));cur.at=i;
  cur.items.forEach((it,k)=>it.el.classList.toggle("on",k===i));
  const el=cur.items[i].el;cur.menu.setAttribute("aria-activedescendant",el.id);
  if(scroll)el.scrollIntoView({block:"nearest"});
}
function step(from,dir){  // next enabled item
  let i=from;for(let k=0;k<cur.items.length;k++){i+=dir;if(i<0||i>=cur.items.length)return from;if(!cur.items[i].opt.disabled)return i}return from;
}
function place(){
  const {sel,menu}=cur,r=sel.getBoundingClientRect(),vh=innerHeight,vw=innerWidth;
  menu.style.minWidth=Math.max(r.width,140)+"px";menu.style.maxWidth=Math.min(420,vw-16)+"px";
  const below=vh-r.bottom-8,above=r.top-8,want=Math.min(menu.scrollHeight,320),up=below<Math.min(want,180)&&above>below;
  menu.style.maxHeight=Math.max(120,Math.min(320,up?above:below))+"px";
  const h=Math.min(want,parseFloat(menu.style.maxHeight));
  menu.style.top=(up?r.top-h-4:r.bottom+4)+"px";
  menu.style.left=Math.max(8,Math.min(r.left,vw-menu.offsetWidth-8))+"px";
  menu.classList.toggle("up",up);
}
let uid=0;
function open(sel){
  close(false);
  const menu=document.createElement("div");
  menu.className="hsel-menu";menu.setAttribute("role","listbox");menu.tabIndex=-1;menu.id="hsel"+(++uid);
  const label=sel.getAttribute("aria-label")||sel.labels?.[0]?.textContent?.trim()||"";
  if(label)menu.setAttribute("aria-label",label);
  const items=[];let html="";
  for(const o of opts(sel)){
    const g=o.parentElement instanceof HTMLOptGroupElement?o.parentElement:null;
    if(g&&o===g.querySelector("option"))html+=`<div class="hsel-group" role="presentation">${esc(g.label)}</div>`;
    if(o.hidden)continue;
    const id=menu.id+"-"+items.length;
    html+=`<div class="hsel-opt${o.selected?" sel":""}${o.disabled?" off":""}" role="option" id="${id}" data-i="${items.length}" aria-selected="${o.selected}"${o.disabled?' aria-disabled="true"':""}><span>${esc(o.textContent)}</span>${o.selected?'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 5 5 9-10"/></svg>':""}</div>`;
    items.push({opt:o});
  }
  menu.innerHTML=html;
  items.forEach((it,k)=>it.el=menu.querySelector(`[data-i="${k}"]`));
  const host=sel.closest("dialog[open]")||document.body;
  host.appendChild(menu);  // inside an open modal dialog, or the rest of the page is inert
  if(menu.showPopover){menu.popover="manual";menu.showPopover()}
  cur={sel,menu,items,at:0,typed:"",typedAt:0};
  sel.setAttribute("aria-expanded","true");
  place();
  const start=items.findIndex(it=>it.opt.index===sel.selectedIndex);
  mark(start<0?step(-1,1):start);
  menu.addEventListener("mousedown",e=>e.preventDefault());  // keep focus on the select
  menu.addEventListener("click",e=>{const el=e.target.closest(".hsel-opt");if(el)choose(+el.dataset.i)});
  menu.addEventListener("mousemove",e=>{const el=e.target.closest(".hsel-opt");if(el&&+el.dataset.i!==cur?.at&&!el.classList.contains("off"))mark(+el.dataset.i,false)});
  addEventListener("resize",onAway,true);addEventListener("scroll",onAway,true);
}

function key(e){
  const sel=e.target;
  if(!cur||cur.sel!==sel){
    if(!usable(sel))return;
    if(e.key===" "||e.key==="Enter"||e.key==="F4"||(e.altKey&&(e.key==="ArrowDown"||e.key==="ArrowUp"))){e.preventDefault();open(sel)}
    return;
  }
  const k=e.key;
  if(k==="Escape"){e.preventDefault();e.stopPropagation();close()}  // don't close a dialog around it
  else if(k==="Tab")close(false);
  else if(k==="Enter"||k===" "&&!cur.typed){e.preventDefault();choose(cur.at)}
  else if(k==="ArrowDown"){e.preventDefault();mark(step(cur.at,1))}
  else if(k==="ArrowUp"){e.preventDefault();mark(step(cur.at,-1))}
  else if(k==="Home"){e.preventDefault();mark(step(-1,1))}
  else if(k==="End"){e.preventDefault();mark(step(cur.items.length,-1))}
  else if(k==="PageDown"){e.preventDefault();mark(Math.min(cur.items.length-1,cur.at+8))}
  else if(k==="PageUp"){e.preventDefault();mark(Math.max(0,cur.at-8))}
  else if(k.length===1&&!e.ctrlKey&&!e.metaKey&&!e.altKey){
    e.preventDefault();const now=Date.now();cur.typed=(now-cur.typedAt>700?"":cur.typed)+k.toLowerCase();cur.typedAt=now;
    const n=cur.items.length,from=cur.typed.length===1?cur.at+1:cur.at;
    for(let j=0;j<n;j++){const i=(from+j)%n,it=cur.items[i];if(!it.opt.disabled&&it.opt.textContent.trim().toLowerCase().startsWith(cur.typed)){mark(i);break}}
  }
}
document.addEventListener("mousedown",e=>{
  const sel=e.target instanceof Element?e.target.closest("select"):null;
  if(cur&&!cur.menu.contains(e.target)&&cur.sel!==sel)close(false);
  if(!sel||e.button!==0||!usable(sel))return;
  e.preventDefault();
  if(cur&&cur.sel===sel){close();return}
  sel.focus({preventScroll:true});open(sel);
},true);
document.addEventListener("keydown",e=>{if(e.target instanceof HTMLSelectElement)key(e)},true);  // focus stays on the select while open
document.addEventListener("focusout",e=>{if(cur&&e.target===cur.sel&&!cur.menu.contains(e.relatedTarget))setTimeout(()=>{if(cur&&document.activeElement!==cur.sel)close(false)},0)});
/* a re-render replaces the select: drop a list whose select is gone */
HO.on("render",()=>{if(cur&&!cur.sel.isConnected)close(false)});
HO.dropdown={open:s=>usable(s)&&open(s),close:()=>close(false),isOpen:()=>!!cur};
})();
