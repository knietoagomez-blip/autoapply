/* Focus mode hides navigation chrome while keeping search, profile, and an obvious exit. */
(()=>{
const KEY="focus_mode";
const on=()=>localGet(KEY)==="1";
function paint(){
  document.body.classList.toggle("focus-mode",on());
  const b=document.getElementById("focusToggle");if(b){b.textContent=on()?"Exit focus":"Focus";b.setAttribute("aria-pressed",String(on()));b.title=on()?"Exit focus mode":"Hide navigation for a focused review"}
}
function toggle(){localSet(KEY,on()?"0":"1");paint()}
HO.focus={toggle,on};
document.addEventListener("DOMContentLoaded",()=>{
  const top=document.querySelector(".top");if(top&&!document.getElementById("focusToggle")){
    const b=document.createElement("button");b.id="focusToggle";b.className="focus-toggle";b.type="button";b.onclick=toggle;top.insertBefore(b,document.getElementById("acct"));
  }
  paint();
});
})();
