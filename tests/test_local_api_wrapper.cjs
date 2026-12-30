const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const calls = [];
const window = {location:{href:"http://127.0.0.1:18765/",origin:"http://127.0.0.1:18765"},
                fetch:(url,options)=>{calls.push({url,options});return Promise.resolve("ok");}};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,"../ap_map_overlay/static/modules/local_api.js"),"utf8"),{window,URL,Headers,TypeError});
window.StarAtlasLocalFetch("/api/filters");
window.StarAtlasLocalFetch("/api/gps/delete",{method:"POST"});
window.StarAtlasLocalFetch("/api/workshop/routes/42",{method:"DELETE",headers:{"Content-Type":"application/json"}});
assert.equal(calls[0].options.headers.get("X-StarAtlas-Local"),null);
assert.equal(calls[1].options.headers.get("X-StarAtlas-Local"),"1");
assert.equal(calls[2].options.headers.get("X-StarAtlas-Local"),"1");
assert.equal(calls[2].options.headers.get("Content-Type"),"application/json");
assert.throws(()=>window.StarAtlasLocalFetch("https://evil.invalid/api",{method:"POST"}));
assert.equal(calls.length,3);
console.log("local API wrapper: PASS");
