"use strict";
const $ = id => document.getElementById(id);
const token = location.hash.slice(1);
const labels = {awaiting_reply:"Awaiting reply",collecting:"Collecting details",awaiting_confirmation:"Needs confirmation",write_pending:"Updating TMS",resolved:"Request resolved",human_review:"Desk review",closed:"Chat closed",opted_out:"Opted out"};
const reasons = {CUSTOMER_NOT_REACHABLE:"Customer not reachable",ADDRESS_ISSUE:"Address issue",FUTURE_DELIVERY_REQUESTED:"Future delivery",CUSTOMER_REFUSED:"Delivery refused",COD_NOT_READY:"Cash payment issue"};
const langs = {en:"English",hinglish:"Hinglish",hi:"हिन्दी",ta:"தமிழ்"};
const hints = {
 en:{yes:"Yes, correct",no:"No",slot:"Tomorrow morning",address:"Wrong address",prepaid:"I want to pay online",rto:"I want to return it",placeholder:"Type a message…"},
 hinglish:{yes:"Haan sahi hai",no:"Nahi",slot:"Kal subah",address:"Address galat hai",prepaid:"Online payment chahiye",rto:"Order nahi chahiye",placeholder:"Message likhiye…"},
 hi:{yes:"हाँ, सही है",no:"नहीं",slot:"कल सुबह",address:"पता गलत है",prepaid:"ऑनलाइन भुगतान करना है",rto:"ऑर्डर वापस करना है",placeholder:"संदेश लिखें…"},
 ta:{yes:"ஆம், சரி",no:"இல்லை",slot:"நாளை காலை",address:"முகவரி தவறு",prepaid:"ஆன்லைனில் பணம் செலுத்தலாமா?",rto:"திருப்பி அனுப்புங்கள்",placeholder:"செய்தியை எழுதுங்கள்…"}
};
let state=null, sending=false, polling=false, lastFingerprint="", requestId=null, uncertainText=null, stopped=false;
function element(tag,cls,text){const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n}
function notice(text){$("notice").hidden=!text;$("notice").textContent=text||""}
function makeTime(s){try{return new Intl.DateTimeFormat(undefined,{hour:"numeric",minute:"2-digit"}).format(new Date(s))}catch{return ""}}
function dayText(s){try{return new Intl.DateTimeFormat(undefined,{month:"short",day:"numeric",year:"numeric"}).format(new Date(s))}catch{return "Conversation"}}
async function api(path,body){
 const options={headers:{Authorization:"Bearer "+token},cache:"no-store"};
 if(body){options.method="POST";options.headers["Content-Type"]="application/json";options.body=JSON.stringify(body)}
 const response=await fetch(path,options);
 if(!response.ok){const error=await response.json().catch(()=>({}));const e=new Error(typeof error.detail==="string"?error.detail:"Request failed");e.status=response.status;throw e}
 return response.json();
}
function setControls(){
 const available=!!(state&&state.can_message&&!sending);$("message").disabled=!available;$("send").disabled=!available||!$("message").value.trim();$("stop").disabled=!(state&&state.can_opt_out&&!sending);
 if(state){$("message").placeholder=state.can_message?(hints[state.language]||hints.en).placeholder:"Conversation is not accepting messages"}
}
function render(data){
 state=data;
 $("shipment-info").hidden=false;$("merchant").textContent=data.brand||"Order";$("awb").textContent="•••• "+data.awb_tail;$("reason").textContent=reasons[data.reason]||"Delivery issue";$("language").textContent=langs[data.language]||"English";
 $("agent-sub").textContent=data.owner==="human"?"Operations desk":"Delivery assistant";
 $("state-badge").textContent=labels[data.state]||data.state.replaceAll("_"," ");$("state-badge").dataset.state=data.state;
 const fingerprint=JSON.stringify(data.messages);
 if(lastFingerprint!==fingerprint){
  const thread=$("thread"), nearBottom=thread.scrollHeight-thread.scrollTop-thread.clientHeight<100, first=!lastFingerprint;
  thread.replaceChildren();let day="";
  for(const msg of data.messages){
   const newDay=dayText(msg.at);if(newDay!==day){thread.append(element("div","date-divider",newDay));day=newDay}
   const row=element("div","message-row "+(msg.sender==="customer"?"customer":"agent"));
   row.append(element("div","bubble",msg.text));row.append(element("span","message-meta",(msg.sender==="customer"?"You":msg.sender==="human"?"Operations":"Dellivery")+" · "+makeTime(msg.at)));
   thread.append(row);
  }
  if(!data.messages.length)thread.append(element("div","welcome-state",data.state==="opted_out"?"You have opted out of delivery messages.":"No messages in this conversation."));
  if(first||nearBottom||sending)thread.scrollTop=thread.scrollHeight;
  lastFingerprint=fingerprint;
 }
 const h=hints[data.language]||hints.en;const list=$("suggestions");list.replaceChildren();list.hidden=!data.can_message||sending;
 if(!list.hidden){const options=data.state==="awaiting_confirmation"?[h.yes,h.no]:data.state==="awaiting_reply"?[["reattempt",h.slot],["address",h.address],["payment-mode",h.prepaid],["rto",h.rto]].filter(([action])=>!data.allowed_actions||data.allowed_actions.includes(action)).map(([,text])=>text):[];
  list.hidden=options.length===0;for(const text of options){const b=element("button","suggestion",text);b.type="button";b.addEventListener("click",()=>{$("message").value=text;setControls();$("message").focus()});list.append(b)}
 }
 setControls();
}
function invalidLink(text){
 stopped=true;state=null;$("state-badge").textContent="Link unavailable";$("thread").replaceChildren(element("div","welcome-state",text));setControls();
}
async function refresh(){
 if(polling||sending||stopped)return;polling=true;
 try{render(await api("/api/chat"));if(!uncertainText)notice("")}
 catch(e){if(e.status===401||e.status===404)invalidLink("This conversation link is invalid or expired. Ask the delivery desk for a new link.");else notice("Connection interrupted. We’ll retry shortly.")}
 finally{polling=false}
}
async function send(text){
 if(sending||!state||!text.trim())return;
 if(uncertainText&&text!==uncertainText){requestId=null;uncertainText=null}
 requestId=requestId||crypto.randomUUID();sending=true;notice("Sending…");setControls();
 try{const data=await api("/api/chat/messages",{text,request_id:requestId});uncertainText=null;requestId=null;$("message").value="";render(data);notice("")}
 catch(e){if(e.status===401||e.status===404){invalidLink("Your link has expired. Ask for a new link.");notice("")}
 else{uncertainText=text;notice(e.status===409?"This message may already have been processed. Check the conversation before sending again.":"Unable to confirm the message. Check the conversation before sending again.");}}
 finally{sending=false;setControls();if(state)render(state);if(!stopped)await refresh()}
}
$("compose").addEventListener("submit",e=>{e.preventDefault();send($("message").value.trim())});
$("message").addEventListener("input",()=>{setControls();$("message").style.height="auto";$("message").style.height=Math.min(100,$("message").scrollHeight)+"px"});
$("message").addEventListener("keydown",e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();if(!$("send").disabled)$("compose").requestSubmit()}});
$("stop").addEventListener("click",()=>{if(state?.can_opt_out&&window.confirm("Stop delivery messages for this customer?"))send("STOP")});
if(!token)invalidLink("Open the private customer chat link provided by the delivery desk. For a sandbox test, use the demo launcher.");
else{refresh();setInterval(refresh,3000)}
