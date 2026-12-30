"use strict";
// Executes the exact shipped render sub-blocks with a mocked canvas and state.
// No DOM/browser, network, GPU, game, image capture, input or profile I/O.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const staticRoot = path.join(__dirname, "..", "ap_map_overlay", "static");
const js = fs.readFileSync(path.join(staticRoot, "app.js"), "utf8");
const html = fs.readFileSync(path.join(staticRoot, "index.html"), "utf8");
function section(a,b){
  const i=js.indexOf(a), j=js.indexOf(b,i+a.length);
  assert(i>=0 && j>i); return js.slice(i,j);
}
const render = section("      const drawGpsSegment =", "      for (let i = 0; i < scrPts.length; i++) {");
const focus = section("    const focusPlayer = () => {", '    window.addEventListener("keydown", async (e) => {');
let passed=0;
function check(name, fn){fn();passed++;console.log("PASS "+name);}
function fixture({known=true,otherArea=false,completed=false,transfer=false,split=false,idx=1,near=false,paused=false}={}){
  const wps=[{wx:10,wz:10,npx:10,npy:10,segment_id:0},
      {wx:100,wz:100,npx:100,npy:100,segment_id:split?1:0},
      {wx:200,wz:120,npx:200,npy:120,segment_id:split?1:0}];
  const scrPts=wps.map(p=>[p.npx,p.npy]);
  const state={gps:{completed,paused,at_transfer:transfer,waypoints:wps,active_idx:idx},vision:{
    player_known:known,active_area_id:otherArea?101000:100000,player_npx:near?90:0,player_npy:near?90:0,
    player_wx:near?90:0,player_wz:near?90:0}};
  const before=JSON.stringify(state);
  let dash=[],points=[],stack=[],strokes=[],calls=[];
  const ctx={
    save(){stack.push(dash.slice());},restore(){dash=stack.pop();},setLineDash(v){dash=Array.from(v);},
    beginPath(){points=[];},moveTo(x,y){points.push([x,y]);},lineTo(x,y){points.push([x,y]);},
    closePath(){},stroke(){if(points.length===2)strokes.push({points:points.slice(),dash:dash.slice(),alpha:this.globalAlpha,color:this.strokeStyle});},
    translate(){},rotate(){},fill(){}
  };
  const sandbox={ctx,state,wps,scrPts,actIdx:completed?wps.length:idx,area:{area_id:100000},
      splitEnabled:split,segments:split?[{color:"#fff"},{color:"#eee"}]:null,
      runColor:i=>split?(wps[i].segment_id?"#eee":"#fff"):null,
      nativeToScreen:(x,y)=>[x,y],
      fetch(){calls.push("fetch");throw Error("unexpected network");},setTimeout(){calls.push("timer");throw Error("unexpected timer");}};
  vm.runInNewContext(render,sandbox);
  assert.equal(JSON.stringify(state),before);assert.deepEqual(calls,[]);assert.deepEqual(dash,[]);
  // Each shadow+colored line is a pair; use colored strokes to assess geometry.
  assert.equal(strokes.length%2,0);
  return strokes.filter((_,i)=>i%2===1);
}
check("direct connector dashed, previous/future legs solid and exact",()=>{
 const s=fixture();assert.equal(s.length,3);
 assert.deepEqual(s[0].points,[[0,0],[100,100]]);assert.deepEqual(s[0].dash,[7,5]);
 assert.deepEqual(s[1].points,[[10,10],[100,100]]);assert.deepEqual(s[2].points,[[100,100],[200,120]]);
 assert.deepEqual(s[1].dash,[]);assert.deepEqual(s[2].dash,[]);
 assert.equal(s[1].alpha,.36);assert.equal(s[2].alpha,.96);
});
check("no known player removes only direct connector",()=>{const s=fixture({known:false});assert.equal(s.length,2);assert(s.every(x=>!x.dash.length));});
check("wrong region removes only direct connector",()=>{const s=fixture({otherArea:true});assert.equal(s.length,2);assert(s.every(x=>!x.dash.length));});
check("completed route only solid dimmed original",()=>{const s=fixture({completed:true});assert.equal(s.length,2);assert(s.every(x=>x.alpha===.56&&!x.dash.length));});
check("segmented route never bridges break, distant transfer suppresses connector",()=>{const s=fixture({split:true,transfer:true});assert.equal(s.length,1);assert.deepEqual(s[0].points,[[100,100],[200,120]]);assert.deepEqual(s[0].dash,[]);});
check("near transfer follows existing gate without adding bridge",()=>{const s=fixture({split:true,transfer:true,near:true});assert.equal(s.length,2);assert.deepEqual(s[0].dash,[7,5]);assert.deepEqual(s[0].points,[[90,90],[100,100]]);assert.deepEqual(s[1].dash,[]);});
check("first checkpoint keeps original future legs solid",()=>{const s=fixture({idx:0});assert.equal(s.length,3);assert.deepEqual(s[0].dash,[7,5]);assert(s.slice(1).every(x=>!x.dash.length));});
function focusFixture(known,otherArea){
 const state={currentAreaId:100000,vision:{player_known:known,active_area_id:otherArea?101000:100000,player_npx:300,player_npy:500}};
 const buttons={btnFocusPlayer:{},btnFocusPlayerRoute:{}},calls=[];
 vm.runInNewContext(focus,{state,document:{getElementById:id=>buttons[id]},window:{innerWidth:1000,innerHeight:800},
 switchArea:(id,manual)=>{calls.push(["switch",id,manual]);state.currentAreaId=id;},
 refreshLive:()=>calls.push(["refresh"]),requestRender:()=>calls.push(["render"]),fitCurrentArea:()=>calls.push(["fit"])});
 assert.equal(buttons.btnFocusPlayer.onclick,buttons.btnFocusPlayerRoute.onclick);
 buttons.btnFocusPlayerRoute.onclick();
 return {state,calls};
}
check("route focus uses exact existing map focus handler, no extra poll same area",()=>{
 const {state,calls}=focusFixture(true,false);assert.deepEqual(calls,[["render"]]);assert.equal(state.camZoom,1.35);assert.equal(state.camLeft,300-658/1.35);assert.equal(state.camTop,500-400/1.35);
});
check("different-area focus retains one existing refresh",()=>{const {calls}=focusFixture(true,true);assert.deepEqual(calls,[["switch",101000,false],["refresh"],["render"]]);});
check("unknown fix retains existing fit fallback",()=>{assert.deepEqual(focusFixture(false,false).calls,[["fit"]]);});
check("route panel includes one focus button and direct-line caveat",()=>{
 assert.equal((html.match(/id="btnFocusPlayerRoute"/g)||[]).length,1);
 assert(html.includes('id="gpsPanel"'));assert(html.includes("\uc2e4\uc120: \uc6d0\ub798 \uacbd\ub85c"));
 assert(html.includes("\uc2e4\uc81c \uc774\ub3d9 \uac00\ub2a5\uc131 \ubbf8\ud655\uc778"));
});
check("paused route retains exact original legs, no lead connector/network",()=>{
 const s=fixture({paused:true});assert.equal(s.length,2);
 assert.deepEqual(s[0].points,[[10,10],[100,100]]);
 assert.deepEqual(s[1].points,[[100,100],[200,120]]);
 assert(s.every(x=>!x.dash.length));
});
check("paused status preserves exact cursor and hides remaining/distance cues",()=>{
 const code=section("    const areaInfo = state.areaMap[g.area_id];","    const actIdx = g.completed");
 const g={area_id:100000,active_idx:1,completed:false,paused:true,remaining_m:200};
 const before=JSON.stringify(g),statusEl={};
 vm.runInNewContext(code,{g,state:{areaMap:{},currentAreaId:100000},wps:[1,2,3],statusEl,
 areaDisplayName:()=>"",fetch(){throw Error("unexpected fetch")},setTimeout(){throw Error("unexpected timer")}});
 assert.equal(statusEl.textContent,"2/3 지점 · 안내 일시정지");
 assert.equal(JSON.stringify(g),before);
 const rowMeta=section("      let rightMeta = isDone","      const leftSpan = document.createElement");
 const box={g,isDone:false,isAct:true,state:{vision:{player_known:true,active_area_id:100000,player_wx:0,player_wz:0}},wp:{wx:100,wz:0}};
 vm.runInNewContext(rowMeta+"this.meta=rightMeta;",box);
 assert.equal(box.meta,"일시정지");
});
console.log("PASS "+passed+"/13");