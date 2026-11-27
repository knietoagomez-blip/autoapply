/* export (T39): "Export CSV" on Applications. Built in the page from the rows already loaded, so it works offline
   and during a run. UTF-8 with BOM (Excel), CRLF, RFC 4180 quoting, formula guard on every cell. */
(function(){
  const COLS=["firm","title","location","desk","status","status_label","interviewing","posted","found","sent_on","closes","url","notes","my_notes"];
  let open=false,bound=false;

  /* Titles and firms come from scraped postings: a cell that starts like a formula gets a leading ' */
  function cell(v){
    let s=String(v??"");
    if(/^[=+\-@\t\r]/.test(s))s="'"+s;
    return /[",\r\n]/.test(s)?'"'+s.replace(/"/g,'""')+'"':s;
  }
  const slug=s=>(String(s||"").toLowerCase().replace(/[^a-z0-9]+/g,"-").replace(/^-+|-+$/g,"")||"profile");
  const today=()=>{const d=new Date(),p=n=>String(n).padStart(2,"0");return `${d.getFullYear()}-${p(d.getMonth()+1)}-${p(d.getDate())}`};

  function toCsv(rows,sent){
    const cols=HO.ats?.on()?[...COLS,"ats"]:COLS;   // T50: only for a tracker that has the column
    const lines=[cols.join(",")];
    for(const r of rows){
      const h=(sent&&sent[r.url])||"";
      const v={...r,status_label:stAll()[view(r)]||r.status,interviewing:isInt(r)?"yes":"",sent_on:h,closes:r.closes||"",my_notes:r.my_notes||""};
      lines.push(cols.map(c=>cell(v[c])).join(","));
    }
    return "﻿"+lines.join("\r\n")+"\r\n";
  }

  async function sentDates(){
    try{const h=await HO.history();const o={};
      for(const [u,j] of Object.entries(h.jobs||{}))if(j&&j.sent)o[u]=j.sent;return o}
    catch(e){return {}}   // history is optional: leave the column blank
  }

  async function exportRows(rows){
    open=false;render();
    const blob=new Blob([toCsv(rows,await sentDates())],{type:"text/csv;charset=utf-8"});
    const a=document.createElement("a");
    a.href=URL.createObjectURL(blob);a.download=`handsoff-${slug(typeof label==="function"&&me()?label(me()):S.person)}-${today()}.csv`;
    document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),4000);
    toast(`Exported ${rows.length} job${rows.length===1?"":"s"}`);
  }

  HO.slot("apps-actions",()=>{
    const n=filtered().length,m=S.rows.length;
    return `<span class="expwrap"><button class="btn" id="expBtn" aria-haspopup="true" aria-expanded="${open}" ${m?"":"disabled"}>${ic("doc")}Export CSV</button>`
      +(open?`<div class="expmenu" role="menu"><button role="menuitem" id="expView">This view (${n} job${n===1?"":"s"})</button><button role="menuitem" id="expAll">Everything (${m} job${m===1?"":"s"})</button></div>`:"")+`</span>`;
  },60);

  HO.on("render",screen=>{
    if(screen!=="apps")return;
    const b=document.getElementById("expBtn");
    if(b)b.onclick=()=>{open=!open;render();if(open)document.getElementById("expView")?.focus()};
    const v=document.getElementById("expView"),a=document.getElementById("expAll");
    if(v)v.onclick=()=>exportRows(filtered());
    if(a)a.onclick=()=>exportRows(S.rows);
    if(!bound){bound=true;   // one listener, added the first time the Applications screen draws
      document.addEventListener("keydown",e=>{if(e.key==="Escape"&&open){open=false;render()}});
      document.addEventListener("click",e=>{if(open&&!e.target.closest(".expwrap")){open=false;render()}});
    }
  });
  HO.on("person",()=>{open=false});
  HO.export={toCsv,cell};
})();
