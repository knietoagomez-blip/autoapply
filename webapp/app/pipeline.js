/* Compact application pipeline for the Overview. Each stage opens its matching Applications filter. */
(()=>{
const groups=()=>[
  {key:"new",label:"To apply",color:"var(--info)",match:r=>r.status==="new"&&(!S.approval||!!r.approved_at)},
  {key:S.approval?"review":"reviewed",label:S.approval?"Needs review":"At review",color:"var(--warn)",match:r=>S.approval?view(r)==="review":r.status==="reviewed"},
  {key:"submitted",label:"Submitted",color:"var(--ok)",match:r=>r.status==="submitted"},
  {key:"interviewing",label:"Interviewing",color:"var(--accent)",match:r=>!!String(r.interviewing||"").trim()}
];
HO.slot("overview-after-stats",()=>{
  const rows=S.rows||[],stages=groups(),counts=stages.map(g=>rows.filter(g.match).length);
  return `<section class="pipeline panel" aria-label="Application pipeline">
    <div class="pipeline-head"><div><span class="eyebrow">Application pipeline</span><p class="s">A live view of where each application stands</p></div>
      <span class="pipeline-live"><i></i> TRACKING</span></div>
    <div class="pipeline-track">${stages.map((g,i)=>`<button class="pipeline-stage" data-s="apps" data-f="${g.key}" style="--stage:${g.color}" aria-label="${counts[i]} ${g.label}">
      <span class="pipeline-top"><i class="pipeline-dot"></i><span class="pipeline-count">${counts[i]}</span></span>
      <span class="pipeline-name">${g.label}</span>${i<groups.length-1?'<i class="pipeline-link" aria-hidden="true"></i>':""}</button>`).join("")}</div>
  </section>`;
},10);
})();
