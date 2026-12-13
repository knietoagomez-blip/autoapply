/* Settings window (Dec 2, option B): a big dialog with its own side menu and search, one section at a time.
   Features still add plain <fieldset><legend> blocks through the "settings" slot; this file only groups them.
   A fieldset whose legend isn't listed in SECTIONS goes to "More". Every setting saves when it changes. */
(()=>{
const SECTIONS=[
  ["App",[["Appearance",["Appearance","Application list","Firm logos","Celebrations"]],
          ["Notifications",["Desktop alerts","Follow-up nudges"]],
          ["Goals & runs",["Weekly goal","Live picture"]]]],
  ["Profile",[["Email",["Email connections","Inbox reader"]],["Passwords",["Passwords"]],["Keys",["Keys","AI drafts"]],
          ["Job filters",["Job filters"]],["Recruiting season",["Recruiting season"]]]],
  ["This Mac",[["Move to a new Mac",["Move to a new Mac"]],["Privacy",["Share fill counts"]],["Report a problem",["Report a problem"]]]]];
const sectionOf=legend=>{for(const[,items]of SECTIONS)for(const[name,legends]of items)if(legends.includes(legend))return name;return"More"};
let current="Appearance",query="";
const body=()=>document.getElementById("settingsBody");
const fields=()=>[...(body()?.querySelectorAll(":scope > fieldset")||[])];
const legendOf=f=>f.querySelector("legend")?.textContent.trim()||"";
function present(){const have=new Set(fields().map(f=>sectionOf(legendOf(f))));return have}
function drawNav(){
  const nav=document.getElementById("setNav");if(!nav)return;const have=present();
  const groups=SECTIONS.map(([g,items])=>[g,items.map(i=>i[0]).filter(n=>have.has(n))]).filter(([,n])=>n.length);
  if(have.has("More"))groups.push(["Other",["More"]]);
  nav.innerHTML=groups.map(([g,names])=>`<div class="sw-group">${g}</div>`+names.map(n=>`<button type="button" class="sw-item${n===current&&!query?" on":""}" data-set-nav="${n}" ${n===current&&!query?'aria-current="page"':""}>${n}</button>`).join("")).join("");
}
function apply(){
  const list=fields();if(!list.length){document.getElementById("setSection").textContent="Settings";drawNav();return}
  const have=present();if(!have.has(current))current=[...have][0];
  const q=query.trim().toLowerCase();let shown=0;
  list.forEach(f=>{const hit=q?f.textContent.toLowerCase().includes(q):sectionOf(legendOf(f))===current;f.hidden=!hit;if(hit)shown++;
    f.classList.toggle("sw-solo",!q&&list.filter(x=>sectionOf(legendOf(x))===current).length===1)});
  list.forEach(f=>f.classList.remove("sw-first"));list.find(f=>!f.hidden)?.classList.add("sw-first");
  document.getElementById("setSection").textContent=q?(shown?`Results for “${query.trim()}”`:"No settings match"):current;
  let none=body().querySelector(".sw-none");
  if(q&&!shown){if(!none){none=document.createElement("p");none.className="s sw-none";body().append(none)}none.textContent="Try another word, like alerts, theme or password."}else none?.remove();
  drawNav();
}
function show(name){if(name)current=name;query="";const f=document.getElementById("setFind");if(f)f.value="";apply();document.querySelector("#settingsDlg .sw-main")?.scrollTo(0,0)}
HO.settings={show,sectionOf};
HO.on("settings-open",target=>{
  query="";const find=document.getElementById("setFind");if(find)find.value="";
  if(typeof target==="string")current=sectionOf(target)==="More"&&!SECTIONS.some(([,i])=>i.some(x=>x[0]===target))?sectionOf(target):(SECTIONS.flatMap(([,i])=>i).find(x=>x[0]===target)?target:sectionOf(target));
  apply();
});
document.addEventListener("DOMContentLoaded",()=>{
  const nav=document.getElementById("setNav"),find=document.getElementById("setFind"),b=body();
  nav?.addEventListener("click",e=>{const x=e.target.closest("[data-set-nav]");if(x)show(x.dataset.setNav)});
  find?.addEventListener("input",()=>{query=find.value;apply()});
  find?.addEventListener("keydown",e=>{if(e.key==="Escape"&&find.value){e.preventDefault();e.stopPropagation();show()}});
  if(b)new MutationObserver(m=>{if(m.some(r=>[...r.addedNodes].some(n=>n.tagName==="FIELDSET")))apply()}).observe(b,{childList:true});
});
})();
