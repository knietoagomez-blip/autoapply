/* Theme (light/dark main area). Moved from index.html unchanged; chunk A extends it. */
/* Runs at load so the page never flashes: only sets one attribute here, the rest waits for the page. */
try{document.documentElement.dataset.theme=localStorage.getItem("aa_theme")==="light"?"light":"dark"}catch(e){document.documentElement.dataset.theme="dark"}
/* ---------- theme ---------- */
function applyTheme(t){document.documentElement.dataset.theme=t;localSet("theme",t);
  $("#theme").innerHTML=t==="light"?ic("moon")+"Dark main area":ic("sun")+"Light main area"}
document.addEventListener("DOMContentLoaded",()=>{  // the core script (localGet, $, ic) has run by now
  applyTheme(localGet("theme")==="light"?"light":"dark");
  $("#theme").onclick=()=>applyTheme(document.documentElement.dataset.theme==="light"?"dark":"light");
});

