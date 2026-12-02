/* Theme for the whole app: System (default), Light or Dark. Chunk A.
   aa_theme in localStorage: "light" / "dark" = the user's choice, missing = follow the system. */
(function(){
  const KEY="aa_theme";
  const mq=window.matchMedia?matchMedia("(prefers-color-scheme: dark)"):null;
  const read=()=>{try{const v=localStorage.getItem(KEY);return v==="light"||v==="dark"?v:"system"}catch(e){return"system"}};
  let mode=read();
  const resolved=()=>mode==="system"?(mq&&mq.matches?"dark":"light"):mode;
  function paint(){
    const t=resolved(),root=document.documentElement;
    root.dataset.theme=t;root.dataset.themeMode=mode;  // runs at load too, so there is no flash
    const b=typeof ic==="function"&&document.getElementById("theme");
    if(b){b.innerHTML=t==="dark"?ic("moon")+"Dark mode":ic("sun")+"Light mode";
      b.title=t==="dark"?"Switch to light mode":"Switch to dark mode"}
  }
  function set(m){
    if(m!=="light"&&m!=="dark"&&m!=="system")return;
    mode=m;
    try{m==="system"?localStorage.removeItem(KEY):localStorage.setItem(KEY,m)}catch(e){}
    paint();HO.emit("theme",m,resolved());
  }
  HO.theme={get:()=>mode,resolved,set,toggle:()=>set(resolved()==="dark"?"light":"dark")};
  window.applyTheme=t=>set(t);  // kept for old callers
  if(mq){const f=()=>{if(mode==="system")paint()};mq.addEventListener?mq.addEventListener("change",f):mq.addListener(f)}
  paint();
  HO.slot("settings",()=>`<fieldset id="themeSet"><legend>Appearance</legend>
    ${[["system","System","Match this computer"],["light","Light",""],["dark","Dark",""]].map(([v,l,h])=>
      `<label class="themeopt"><input type="radio" name="themeMode" value="${v}" ${mode===v?"checked":""}><i class="tprev t-${v}" aria-hidden="true"></i> ${l}${h?` <span class="s">${h}</span>`:""}</label>`).join("")}
  </fieldset>`,10);
  document.addEventListener("DOMContentLoaded",()=>{  // the core script (ic, $) has run by now
    paint();
    document.getElementById("theme").onclick=()=>HO.theme.toggle();
    document.addEventListener("change",e=>{if(e.target.name==="themeMode")set(e.target.value)});
  });
})();
