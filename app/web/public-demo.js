"use strict";
const $=id=>document.getElementById(id);
let requestId=null,fingerprint=null;
$("public-form").addEventListener("submit",async e=>{
 e.preventDefault();const b=$("start");b.disabled=true;b.textContent="Opening sandbox conversation…";$("error").hidden=true;
 const body={reason:$("reason").value,language:$("language").value};
 const next=JSON.stringify(body);if(next!==fingerprint){requestId=crypto.randomUUID();fingerprint=next}
 body.request_id=requestId;
 try{const r=await fetch("/api/public-demo/conversations",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body),cache:"no-store"});
 if(!r.ok){const err=await r.json().catch(()=>({}));throw Error(typeof err.detail==="string"?err.detail:"Sandbox request failed")}
 const d=await r.json();location.assign(d.chat_path);
 }catch(err){$("error").textContent=err.message;$("error").hidden=false;b.disabled=false;b.textContent="Start demo chat →"}
});
