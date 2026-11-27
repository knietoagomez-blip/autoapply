/* Desktop alerts. Moved from index.html unchanged except that alertUser goes through HO.notify; chunk E extends it. */
function alertUser(p){
  document.title="● Needs you · HandsOff";
  HO.notify("pause","HandsOff needs you",KIND[p.kind]?.title||"The run is waiting for you");
}
function notify(title,body){
  try{if(document.hidden&&"Notification" in window&&Notification.permission==="granted")new Notification(title,{body,icon:"/favicon.png"})}catch(e){}
}
document.addEventListener("DOMContentLoaded",()=>{$("#notify").onclick=async()=>{
  if(!("Notification" in window))return toast("This browser can't show alerts.",true);
  const r=await Notification.requestPermission();toast(r==="granted"?"Alerts on. You'll get one when a run needs you.":"Alerts are blocked in browser settings.",r!=="granted");
};
});
HO.notify=(type,title,body,opts)=>notify(title,body);  // default: the old behaviour
