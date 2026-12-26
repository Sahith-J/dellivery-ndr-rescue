"use strict";
fetch("/healthz",{cache:"no-store"}).then(r=>{if(!r.ok)throw Error("Unavailable");return r.json()}).then(d=>{
 document.getElementById("live").textContent="Service online";
 for(const [id,enabled] of [["public-entry",d.public_demo_enabled],["eval-entry",d.eval_enabled],["ops-entry",d.ops_enabled],["demo-entry",d.demo_enabled]]) document.getElementById(id).hidden=!enabled;
}).catch(()=>{document.getElementById("live").textContent="Service unavailable · refresh to retry"});
