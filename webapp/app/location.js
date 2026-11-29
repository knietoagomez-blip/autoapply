/* location filter: a "Location" select on Applications. The groups (states, the New York City area) are worked out
   here from each row's location text; nothing is added to the tracker. Text it can't place is "Other": no guessing.
   views.js saves S.loc in saved views, only when one is picked. */
(function(){
  const STATES={AL:"alabama",AK:"alaska",AZ:"arizona",AR:"arkansas",CA:"california",CO:"colorado",CT:"connecticut",DE:"delaware",
    DC:"district of columbia",FL:"florida",GA:"georgia",HI:"hawaii",ID:"idaho",IL:"illinois",IN:"indiana",IA:"iowa",KS:"kansas",
    KY:"kentucky",LA:"louisiana",ME:"maine",MD:"maryland",MA:"massachusetts",MI:"michigan",MN:"minnesota",MS:"mississippi",
    MO:"missouri",MT:"montana",NE:"nebraska",NV:"nevada",NH:"new hampshire",NJ:"new jersey",NM:"new mexico",NY:"new york",
    NC:"north carolina",ND:"north dakota",OH:"ohio",OK:"oklahoma",OR:"oregon",PA:"pennsylvania",RI:"rhode island",
    SC:"south carolina",SD:"south dakota",TN:"tennessee",TX:"texas",UT:"utah",VT:"vermont",VA:"virginia",WA:"washington",
    WV:"west virginia",WI:"wisconsin",WY:"wyoming"};
  /* "Washington" alone could be the state or D.C., so it isn't listed as a name on its own */
  const BY_NAME=new Map(Object.entries(STATES).filter(([,n])=>n!=="washington").map(([k,n])=>[n,k]));
  const CITIES=new Map([["houston","TX"],["atlanta","GA"],["morristown","NJ"]]);
  const isCode=k=>Object.hasOwn(STATES,k);
  const NYC="nyc";
  const NYC_ALONE=/^(nyc|new york|new york city|new york city metropolitan( area)?|greater new york city( area)?|manhattan)$/;
  const NYC_IN={NY:/^(new york|new york city|nyc|manhattan|brooklyn)$/,NJ:/^jersey city$/};

  /* the groups one place name belongs to */
  function place(text){
    let s=text.replace(/\([^)]*\)/g," ").replace(/\bD\.\s?C\./g,"DC").replace(/\s+/g," ").trim().replace(/[,\s]+$/,"");
    const country=/,\s*(united states( of america)?|u\.?s\.?a\.?|u\.?s\.?)$/i;
    const hadCountry=country.test(s);
    s=s.replace(country,"").trim();
    const parts=s.split(",").map(x=>x.trim()).filter(Boolean);
    if(!parts.length)return[];
    const last=parts[parts.length-1], low=last.toLowerCase().replace(/ area$/,""), city=parts.slice(0,-1).join(", ").toLowerCase();
    if(parts.length===1){
      if(hadCountry&&BY_NAME.has(low))return[BY_NAME.get(low)];   // "New York, United States" is the state
      if(NYC_ALONE.test(low))return[NYC,"NY"];
      if(CITIES.has(low))return[CITIES.get(low)];
      if(isCode(last))return[last];
      return BY_NAME.has(low)?[BY_NAME.get(low)]:[];
    }
    const code=last.replace(/\s+\d{5}$/,""), st=isCode(code)?code:BY_NAME.get(low);
    if(!st)return[];
    return Object.hasOwn(NYC_IN,st)&&NYC_IN[st].test(city)?[NYC,st]:[st];
  }

  /* every group a row's location belongs to; several places can be separated by ; | / or "or" */
  function groups(location){
    const s=String(location||"").trim();
    if(!s)return["none"];
    const found=new Set(s.split(/[;|/\n]|\s+or\s+/i).flatMap(place));
    return found.size?[...found]:["other"];
  }

  const label=k=>k===NYC?"New York City area":k==="other"?"Other":k==="none"?"No location":k;
  const rank=k=>k===NYC?0:k==="other"?2:k==="none"?3:1;
  const on=()=>S.rows.some(r=>String(r.location||"").trim());
  const match=r=>!S.loc||!on()||groups(r.location).includes(S.loc);
  HO.loc={on,match,groups};

  HO.slot("apps-above-table",()=>{
    if(!on())return"";
    const n=new Map();
    for(const r of S.rows)for(const k of groups(r.location))n.set(k,(n.get(k)||0)+1);
    if(S.loc&&!n.has(S.loc))n.set(S.loc,0);   /* a saved view can ask for one this person has none of: keep it choosable */
    const keys=[...n.keys()].sort((a,b)=>rank(a)-rank(b)||a.localeCompare(b));
    return `<div class="locbar"><label for="locFilter">Location</label><select class="sel" id="locFilter">
      <option value="">All locations</option>${keys.map(k=>`<option value="${esc(k)}" ${S.loc===k?"selected":""}>${esc(label(k))} (${n.get(k)})</option>`).join("")}</select></div>`;
  },21);

  HO.on("render",()=>{
    const f=document.getElementById("locFilter");
    if(f)f.onchange=()=>{S.loc=f.value;render()};
  });
  /* switching people: views.js clears S.loc, then restores that person's last one */
})();
