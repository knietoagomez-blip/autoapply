/* One-click retry (T40). Only error and retry_later rows (never manual, never possibly sent), and only ones the
   approval gate allows. The page confirms inline, then starts apply.py with those URLs; it stops at every review page. */
const RETRY_CAP=25;
const retryRows=()=>S.rows.filter(r=>(r.status==="error"||r.status==="retry_later")&&canApply(r))
  .sort((a,b)=>(a.found||"").localeCompare(b.found||""));
let retryAsk=false;
function retryButton(){
  const n=retryRows().length;if(!n)return"";
  const busy=running();
  if(retryAsk&&!busy)return `<span class="retry-ask" role="group" aria-label="Confirm retry"><span>Retry ${n>RETRY_CAP?RETRY_CAP+" of "+n:n} job${n===1?"":"s"}? Chrome opens and stops on each review page.</span>
    <button class="btn primary" type="button" data-retry="go">Retry</button><button class="btn" type="button" data-retry="no">Cancel</button></span>`;
  return `<button class="btn" type="button" data-retry="ask" ${busy?'disabled':""} title="Try the jobs that hit an error or asked to come back later">${ic("arrow")}Retry ${n}</button>`;
}
async function retryJobs(urls,note){
  if(!urls.length)return;
  await begin("/api/apply",{urls});
  if(note&&S.screen==="run")toast(note);
}
HO.slot("overview-actions",retryButton,40);
HO.slot("apps-actions",retryButton,40);
HO.slot("row-menu",({row,busy})=>(row.status==="error"||row.status==="retry_later")
  ?`<button data-retry-one="${esc(row.url)}" ${busy||!canApply(row)?"disabled":""}>Try again ${ic("arrow","width:15px;height:15px")}</button>`:"",40);
document.addEventListener("click",e=>{
  const t=e.target.closest&&e.target.closest("[data-retry],[data-retry-one]");if(!t)return;
  if(t.dataset.retryOne){retryJobs([t.dataset.retryOne]);return}
  const k=t.dataset.retry;
  if(k==="ask"){retryAsk=true;render()}
  else if(k==="no"){retryAsk=false;render()}
  else if(k==="go"){
    const rows=retryRows(),urls=rows.slice(0,RETRY_CAP).map(r=>r.url),more=rows.length-urls.length;
    retryAsk=false;retryJobs(urls,more>0?`${urls.length} started, ${more} more next time`:"");
  }
});
HO.on("tracker",()=>{if(!retryRows().length)retryAsk=false});
HO.on("person",()=>{retryAsk=false});
