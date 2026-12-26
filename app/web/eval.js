"use strict";
const $=id=>document.getElementById(id);
let requestId=null,fingerprint=null;
$("eval-form").addEventListener("submit",async e=>{
 e.preventDefault();const b=$("start");b.disabled=true;b.textContent="Opening sandbox conversation…";$("error").hidden=true;
 const body={tms_api_key:$("key").value,awb:$("awb").value.trim(),reason:$("reason").value,language:$("language").value};
 const next=JSON.stringify(body);if(next!==fingerprint){requestId=crypto.randomUUID();fingerprint=next}
 body.request_id=requestId;
 try{const r=await fetch("/api/eval/playground",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body),cache:"no-store"});
 if(!r.ok){const err=await r.json().catch(()=>({}));throw Error(typeof err.detail==="string"?err.detail:"Sandbox request failed")}
 const d=await r.json();$("key").value="";fingerprint=null;location.assign(d.chat_path);
 }catch(err){$("error").textContent=err.message;$("error").hidden=false;b.disabled=false;b.textContent="Start real sandbox chat →"}
});
