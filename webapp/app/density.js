/* Compact row density toggle; saved per browser. */
(()=>{
const on=()=>localGet("compact_rows")==="1";
function paint(){
  document.documentElement.classList.toggle("compact-rows",on());
  document.querySelectorAll(".density-toggle").forEach(b=>{b.textContent=on()?"Comfortable rows":"Compact rows";b.setAttribute("aria-pressed",String(on()))});
}
HO.slot("settings",()=>`<fieldset><legend>Application list</legend><label class="themeopt"><input type="checkbox" id="compactRows" ${on()?"checked":""}> Use compact application rows</label><span class="s">Fit more jobs on screen. Saved in this browser.</span></fieldset>`,35);
HO.on("settings-open",()=>{const c=document.getElementById("compactRows");if(c)c.onchange=()=>{localSet("compact_rows",c.checked?"1":"0");paint()}});
HO.on("render",()=>{
  paint();document.querySelectorAll(".apps .head").forEach(h=>{
    if(h.querySelector(".density-toggle"))return;
    const b=document.createElement("button");b.type="button";b.className="density-toggle";b.onclick=()=>{localSet("compact_rows",on()?"0":"1");paint()};h.appendChild(b);
  });paint();
});
})();
