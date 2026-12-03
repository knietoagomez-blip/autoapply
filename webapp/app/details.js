/* Job details drawer with a small local status timeline. History stays in this browser and is per profile. */
(()=>{
const LABELS={new:"To apply",reviewed:"At review",submitted:"Submitted","submitted?":"Probably submitted",check:"Check if sent",manual:"Do by hand",retry_later:"Retry later",error:"Error",skipped:"Skipped",review:"Needs review",ineligible:"Ineligible"};
const historyKey=()=>"job_history_"+(S.person||"none");
const read=()=>{try{return JSON.parse(localGet(historyKey())||"{}")||{}}catch(e){return{}}};
const write=x=>localSet(historyKey(),JSON.stringify(x));
const timeline=url=>read()[url]||[];
const stamp=t=>new Intl.DateTimeFormat(undefined,{month:"short",day:"numeric",hour:"numeric",minute:"2-digit"}).format(new Date(t));
const daysLeft=s=>{if(!/^\d{4}-\d{2}-\d{2}$/.test(s||""))return null;const now=new Date(),today=Date.UTC(now.getFullYear(),now.getMonth(),now.getDate()),target=Date.UTC(+s.slice(0,4),+s.slice(5,7)-1,+s.slice(8,10));return Math.round((target-today)/86400000)};
let active="";const flashing=new Set();
function record(prev,next){
  if(!S.person||!Array.isArray(prev)||!Array.isArray(next)||!prev.length)return;
  const before=new Map(prev.map(r=>[r.url,r.status])),all=read();let changed=false;
  for(const r of next){const from=before.get(r.url);if(from&&from!==r.status){const list=all[r.url]||[];list.push({status:r.status,from,at:Date.now()});all[r.url]=list.slice(-20);changed=true;flashing.add(r.url)}}
  if(changed)write(all);
}
function section(title,body){return `<section class="detail-section"><h3>${title}</h3>${body}</section>`}
function open(url){
  const r=(S.rows||[]).find(x=>x.url===url);if(!r)return;
  active=url;
  const d=document.getElementById("detailDlg"),firm=(r.firm||"Company").trim();
  const logo=HO.logos?`<span class="flogo c${HO.logos.colorOf(firm)}" data-firm="${esc(firm)}">${esc(HO.logos.monogram(firm))}</span>`:`<span class="detail-mark">${esc(firm.slice(0,1).toUpperCase())}</span>`;
  const statusOptions=Object.entries(LABELS).filter(([k])=>!S.approval||k!=="new");
  if(S.approval&&r.status==="new"&&r.approved_at)statusOptions.unshift(["new","To apply · approved"]);
  const timelineRows=timeline(url).slice().reverse();
  const hist=timelineRows.length?timelineRows.map(x=>`<div class="detail-event"><i></i><div><b>${esc(LABELS[x.status]||x.status)}</b><span>${esc(stamp(x.at))}</span></div></div>`).join(""):`<p class="s">Status changes will appear here as you update this application.</p>`;
  const n=daysLeft(r.closes),close=n===null?"No closing date saved":`<span class="detail-deadline">${esc(r.closes)} · ${esc(n<=0?"closing now":n===1?"tomorrow":`in ${n} days`)}</span>`;
  const notes=(r.my_notes||"").trim();
  d.innerHTML=`<header class="detail-head"><div class="detail-title">${logo}<div><div class="eyebrow">Application dossier</div><h2>${esc(firm)}</h2><p>${esc(r.location||"Location not listed")}</p></div></div><button class="detail-close" type="button" aria-label="Close details">×</button></header>
    <div class="detail-body"><div class="detail-role"><span class="eyebrow">Role</span><h1>${esc(r.title||"(no title)")}</h1><div>${pill(view(r))}${isInt(r)?'<span class="pill p-int">Interviewing</span>':""}</div></div>
      ${section("Update status",`<label class="detail-label" for="detailStatus">Current status</label><div class="detail-status-row"><select class="sel" id="detailStatus" ${running()?"disabled":""}>${statusOptions.map(([k,v])=>`<option value="${esc(k)}" ${view(r)===k?"selected":""}>${esc(v)}</option>`).join("")}</select><button class="btn primary small" id="detailStatusSave" ${running()?"disabled title=\"After the run\"":""}>Update</button></div>${running()?'<p class="s">Status changes are available after the run.</p>':""}`)}
      ${section("Next steps",`<div class="detail-facts"><div><span>Closing date</span><b>${close}</b></div><div><span>Found</span><b>${esc(typeof fmtDate==="function"?fmtDate(r.found):r.found||"Not recorded")}</b></div><div><span>Posted</span><b>${esc(typeof fmtDate==="function"?fmtDate(r.posted):r.posted||"Not recorded")}</b></div><div><span>Desk</span><b>${esc(r.desk||"Not classified")}</b></div></div><div class="detail-actions">${/^https?:\/\//i.test(r.url||"")?`<a class="btn" href="${esc(r.url)}" target="_blank" rel="noopener">Open posting ↗</a>`:""}<button class="btn" id="detailNote">${notes?"Edit notes":"Add notes"}</button></div>`)}
      ${HO.firmInfo?section("About "+esc(firm),`<div id="detailAbout"><p class="s">Looking up ${esc(firm)}…</p></div>`):""}
      ${section("Notes",notes?`<p class="detail-note">${esc(notes)}</p>`:`<p class="s">Keep recruiter names, referral details, and interview notes here.</p>`)}
      ${section("Activity",`<div class="detail-timeline">${hist}</div>`)}</div>`;
  d.querySelector(".detail-close").onclick=()=>d.close();
  d.querySelector("#detailNote").onclick=()=>{d.close();if(typeof editNote==="function")editNote(url)};
  d.querySelector("#detailStatusSave").onclick=async()=>{
    const status=d.querySelector("#detailStatus").value;if(status===view(r))return d.close();
    const b=d.querySelector("#detailStatusSave");b.disabled=true;
    try{setTracker(await api("/api/status",{url,status}));d.close();render();toast(`Moved to ${LABELS[status]||status}`)}catch(e){b.disabled=false;toast(e.message,true)}
  };
  d.showModal();d.querySelector(".detail-close").focus();
  HO.logos?.refresh?.();
  /* T16: the firm's description (firms.js / firm_info.py), filled in when it arrives */
  if(HO.firmInfo)HO.firmInfo(firm).then(i=>{
    const el=document.getElementById("detailAbout");if(!el||active!==url)return;
    const src=i.source==="wikipedia"&&/^https:\/\//.test(i.page||"")?` <a href="${esc(i.page)}" target="_blank" rel="noopener">Wikipedia</a>`:"";
    el.innerHTML=(i.about?`<p class="detail-note">${esc(i.about)}</p>`:`<p class="s">${i.status==="error"||i.status==="offline"?"Couldn't reach Wikipedia right now.":"No description found."}</p>`)
      +`<p class="s">${src?src.trim()+" · ":""}<button class="pc-link" type="button" id="detailAboutEdit">${i.about?"Edit in Firms":"Add a description"}</button></p>`;
    el.querySelector("#detailAboutEdit").onclick=()=>{d.close();HO.openFirm&&HO.openFirm(firm)};
  });
}
HO.on("tracker",record);
HO.on("person",()=>{const d=document.getElementById("detailDlg");if(d?.open)d.close();active=""});
HO.on("render",()=>{
  let d=document.getElementById("detailDlg");if(!d){d=document.createElement("dialog");d.id="detailDlg";d.className="detail-dialog";d.setAttribute("aria-label","Application details");document.body.appendChild(d)}
  document.querySelectorAll("#view tbody tr").forEach(tr=>{
    if(tr.querySelector("[data-details]")||tr.closest(".sctable"))return;  // scholarships are not jobs
    const link=tr.querySelector('a[target="_blank"]'),menu=tr.querySelector(".more"),url=menu?.querySelector("[data-one]")?.dataset.one||link?.href;
    if(!url)return;
    const firm=tr.querySelector(".s")?.textContent||"application";
    const rowUrl=tr.querySelector(".more [data-one]")?.dataset.one||link?.href;
    if(rowUrl&&flashing.has(rowUrl)){tr.classList.add("status-changed");flashing.delete(rowUrl);setTimeout(()=>tr.classList.remove("status-changed"),750)}
    const td=tr.lastElementChild;td.classList.add("detail-cell");
    td.insertAdjacentHTML("afterbegin",`<button class="detail-trigger" type="button" data-details="${esc(url)}" aria-label="View details for ${esc(firm)}" title="Application details"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/></svg></button>`);
  });
});
document.addEventListener("click",e=>{const b=e.target.closest&&e.target.closest("[data-details]");if(b){e.preventDefault();open(b.dataset.details)}});
})();
