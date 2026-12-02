/* How it works (Dec 2, option A "Journey"): a banner, a numbered 4-step track that marks which steps HandsOff
   does and which are the person's, three promise cards, then the "help" slot (shortcuts from keys.js, Health
   check from here, report from report.js) as a row of cards. Plain words only: no Terminal or script names. */
const HowItWorks=(()=>{
  const svg=p=>`<svg viewBox="0 0 24 24" aria-hidden="true">${p}</svg>`;
  const ICON={
    stop:svg('<path d="M12 3 4 6v6c0 4.5 3.4 8.3 8 9 4.6-.7 8-4.5 8-9V6z"/><path d="m9 12 2 2 4-4"/>'),
    lock:svg('<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>'),
    users:svg('<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/><path d="M16 4.5a3.5 3.5 0 0 1 0 7M18 14a6 6 0 0 1 3.5 6"/>'),
    keys:svg('<rect x="2.5" y="6" width="19" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/>'),
    heart:svg('<path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z"/><path d="M8 12h2l1-2 2 4 1-2h2"/>'),
    bug:svg('<path d="M12 3v3M5 21l2-4M19 21l-2-4M3 12h3M18 12h3"/><rect x="7" y="7" width="10" height="11" rx="5"/>')};
  const icon=k=>`<div class="hiw-ic">${ICON[k]||""}</div>`;
  const STEPS=[
    ["Find","HandsOff searches LinkedIn and company job boards for Summer 2027 finance internships and adds the good fits to Applications as <b>To apply</b>.",false],
    ["Fill","Pick jobs and press Apply. A browser window opens and fills each form with your profile, resume and saved answers.",false],
    ["Help when asked","A CAPTCHA, an email code or an empty required box? A card appears in Live run. Do the step in the browser, then press its button.",true],
    ["Check and submit","Every run stops on the review page. Read it over and click Submit yourself, then press <b>I submitted it</b> so the job moves to Submitted.",true]];
  const PROMISES=[
    ["stop","Never submits for you","Nothing is sent until you click Submit on the review page."],
    ["lock","Stays on this computer","The app only answers this computer. Passwords stay in the keychain or secrets.env and never reach this page."],
    ["users","One run per person","Each person has their own browser sign-ins, so one run at a time each. Switch people at the bottom of the sidebar; two people can run side by side."]];
  function view(){
    const steps=STEPS.map(([t,d,you],i)=>`<li class="hiw-step${you?" you":""}"><span class="hiw-num" aria-hidden="true">${i+1}</span>
      <h3>${t}</h3><p>${d}</p><span class="hiw-who">${you?"You":"Automatic"}</span></li>`).join("");
    const help=HO.fill("help");
    return `<div class="hiw">
     <section class="panel hiw-hero" aria-labelledby="hiwTitle"><div class="hiw-cover"><div class="hiw-lbl">How it works</div>
       <h1 id="hiwTitle">You stay in charge.<br>HandsOff does the typing.</h1>
       <p>Four steps from a job posting to a sent application. HandsOff handles the busywork, you handle the decisions.</p></div>
      <ol class="hiw-track">${steps}</ol></section>
     <h2 class="hiw-h">Our promises</h2>
     <div class="hiw-cards">${PROMISES.map(([k,t,d])=>`<div class="panel hiw-prom">${icon(k)}<div><h3>${t}</h3><p>${d}</p></div></div>`).join("")}</div>
     ${help?`<h2 class="hiw-h">Help</h2><div class="hiw-cards hiw-help">${help}</div>`:""}
    </div>`;
  }
  HO.slot("help",()=>`<div class="panel">${icon("heart")}<h3>Health check</h3><p class="sub">Checks your keys, resume and browser in one place.</p>
    <div class="row"><button class="btn" id="hiwDoctor">Open health check</button></div></div>`,60);
  HO.on("render",()=>{const b=document.getElementById("hiwDoctor");if(b)b.onclick=()=>go("doctor")});
  return {view,icon};
})();
