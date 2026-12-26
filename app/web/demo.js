"use strict";
const $=id=>document.getElementById(id);
const reasons={CUSTOMER_NOT_REACHABLE:"Not reachable",ADDRESS_ISSUE:"Address issue",FUTURE_DELIVERY_REQUESTED:"Future delivery",CUSTOMER_REFUSED:"Refused",COD_NOT_READY:"Cash payment issue"};
let access="",busy=false;
function node(tag,cls,text){const x=document.createElement(tag);if(cls)x.className=cls;if(text!==undefined)x.textContent=text;return x}
function error(id,message){$(id).hidden=!message;$(id).textContent=message||""}
async function api(path,body){
 const options={headers:{Authorization:"Bearer "+access},cache:"no-store"};if(body!==undefined){options.method="POST";options.headers["Content-Type"]="application/json";options.body=JSON.stringify(body)}
 const r=await fetch(path,options);if(!r.ok){const d=await r.json().catch(()=>({}));throw new Error(typeof d.detail==="string"?d.detail:"Sandbox request failed")}
 return r.json();
}
function render(rows){
 const q=$("queue");q.replaceChildren();
 if(rows.length===0){q.append(node("p","empty","No imported conversations yet. Create a new sandbox NDR or enable background ingestion."));return}
 for(const c of rows){
  const row=node("div","queue-row"),body=node("div","queue-body");
  body.append(node("strong","",(c.brand||"Order")+" · •••• "+c.awb_tail),node("small","",(reasons[c.reason]||c.reason)+" · "+c.language.toUpperCase()),node("small","queue-state",c.state.replaceAll("_"," ")));
  const b=node("button","","Open chat →");b.type="button";b.addEventListener("click",async()=>{b.disabled=true;error("queue-error","");try{const r=await api("/api/demo/conversations/"+encodeURIComponent(c.id)+"/link",{});location.assign(r.chat_path)}catch(e){error("queue-error",e.message);b.disabled=false}});
  row.append(body,b);q.append(row);
 }
}
$("unlock-form").addEventListener("submit",async e=>{e.preventDefault();const b=e.submitter;b.disabled=true;access=$("token").value;error("auth-error","");try{const data=await api("/api/demo/conversations");$("token").value="";$("unlock").hidden=true;$("workspace").hidden=false;render(data.conversations)}catch(err){access="";error("auth-error",err.message)}finally{b.disabled=false}});
$("refresh").addEventListener("click",async()=>{const b=$("refresh");b.disabled=true;error("queue-error","");try{render((await api("/api/demo/conversations")).conversations)}catch(e){error("queue-error",e.message)}finally{b.disabled=false}});
$("create-form").addEventListener("submit",async e=>{e.preventDefault();if(busy)return;busy=true;const b=$("create");b.disabled=true;b.textContent="Creating sandbox NDR…";error("create-error","");try{const r=await api("/api/demo/conversations",{reason:$("reason-select").value,language:$("lang-select").value,request_id:crypto.randomUUID()});location.assign(r.chat_path)}catch(err){error("create-error",err.message);busy=false;b.disabled=false;b.textContent="Create & open chat →"}});
