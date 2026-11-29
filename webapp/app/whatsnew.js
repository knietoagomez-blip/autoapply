/* R18: "What's new since you last opened HandsOff". Merged PR titles only. Seen version is per browser. */
(()=>{
const KEY="whatsnew_seen";
let data=null,asked=false,hidden=false;
function newer(entries,seen){
  if(!seen)return [];
  for(let i=0;i<entries.length;i++){
    const s=entries[i].sha;
    if(s.startsWith(seen)||seen.startsWith(s))return entries.slice(0,i);
  }
  return entries.slice(0,10);
}
function clean(j){
  if(!j||typeof j!=="object"||!Array.isArray(j.entries))return null;
  const entries=j.entries.filter(e=>e&&typeof e.sha==="string"&&typeof e.title==="string"&&e.title.trim());
  return {version:typeof j.version==="string"&&j.version?j.version:null,entries};
}
function load(){
  if(asked)return;asked=true;
  api("/api/whatsnew").then(j=>{
    data=clean(j);
    if(data&&data.version&&!localGet(KEY))localSet(KEY,data.version);  // first open: nothing to show
    if(S.screen==="overview"&&items().length&&!menuOpen())render();  // only where the card shows; never closes an open row menu
  }).catch(()=>{});
}
function items(){
  if(!data||!data.version||hidden)return [];
  const seen=localGet(KEY);
  if(!seen||seen===data.version)return [];
  return newer(data.entries,seen);
}
HO.slot("overview-after-stats",()=>{
  load();
  const list=items();
  if(!list.length)return "";
  const shown=list.slice(0,10),more=list.length-shown.length;
  return `<section class="whatsnew panel" aria-label="What's new">
    <div class="wn-head"><span class="eyebrow">What's new since you last opened HandsOff</span>
      <button class="wn-dismiss" type="button">Dismiss</button></div>
    <ul class="wn-list">${shown.map(e=>`<li>${esc(e.title)}</li>`).join("")}</ul>
    ${more>0?`<p class="s wn-more">and ${more} more</p>`:""}
  </section>`;
},5);
document.addEventListener("click",e=>{
  if(!e.target.closest(".wn-dismiss"))return;
  if(data&&data.version)localSet(KEY,data.version);
  hidden=true;
  if(typeof render==="function")render();
});
})();
