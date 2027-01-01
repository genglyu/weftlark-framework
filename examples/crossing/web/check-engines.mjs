// Compare two independent builds. The Python route grammar checks both against
// expected paths. This check also covers the exact wire and transition history.
import {spawn} from "node:child_process"
import {readFileSync} from "node:fs"
import {createInterface} from "node:readline"
import assert from "node:assert/strict"

const base=process.env.CARGO_TARGET_DIR || "target";
const app=spawn(base+"/release/grove-crossing",["--stdio"],{timeout:30000,stdio:["pipe","pipe","inherit"]});
const reader=createInterface({input:app.stdout})[Symbol.asyncIterator]();
const wasm=new WebAssembly.Module(readFileSync(base+"/wasm32-unknown-unknown/release/grove_crossing.wasm"));
assert.deepEqual(WebAssembly.Module.imports(wasm),[]);
const {memory,append,dispatch,output_len}=new WebAssembly.Instance(wasm,{}).exports;
const encoder=new TextEncoder(), decoder=new TextDecoder("utf-8",{fatal:true});
function send(input){
  for(const byte of encoder.encode(input)) append(byte);
  const at=dispatch();
  return decoder.decode(new Uint8Array(memory.buffer,at,output_len()));
}
const summary={equal:0,requested:{},errors:{},outcomes:[],byActor:{}};
let frame;
function press(name) {
  const menu=frame.messages.at(-1).updateComponents;
  const button=menu.components.find(c=>c.action?.event.name===name)
  assert(button,"missing button "+name);
  const {context}=button.action.event;
  return JSON.stringify({version:"v0.9",action:{surfaceId:menu.surfaceId,sourceComponentId:button.id,name,context,timestamp:"2000-02-29T21:56:01.902Z"}})
}
async function probe(raw,error){
  app.stdin.write(raw+"\n");
  const native=(await reader.next()).value;
  assert.equal(send(raw),native);
  summary.equal++;
  const result=JSON.parse(native);
  assert.equal(result.error,error)
  if(error) summary.errors[error]=1+(summary.errors[error]||0);
  else frame=result;
}
async function run(name) {
  const old=frame.scene.revision;
  await probe(press(name))
  assert.equal(frame.receipt.requested,name)
  assert.equal(frame.scene.revision,old+1)
  summary.requested[name]=1+(summary.requested[name]||0);
}
const core=({branch,revision,...scene})=>scene;
async function explore(counter) {
  const before=core(frame.scene);
  if (before.delivered!=null) {
    assert.equal(before.delivered,before.tick<=before.due);
    assert.equal(before.comparison.tick,counter.baseline);
    counter.finished++;
    const actors=[...new Set(before.history.map(step=>step.actor))];
    const key=actors.length>1?"mixed":actors[0];
    const acc=summary.byActor[key]??={count:0,onTime:0};
    acc.count++; acc.onTime+=Number(before.delivered);
    counter.onTime+=Number(before.delivered);
    return;
  }
  assert.equal(before.comparison,null);
  const moves=frame.messages.at(-1).updateComponents.components.map(c=>c.action?.event.name)
    .filter(n=>["north","south","deliver","return","repair","pack","scout","step"].includes(n));
  assert(moves.length>0);
  for(const name of moves) {
    await run(name);
    await explore(counter);
    await run("undo");
    assert.deepEqual(core(frame.scene),before);
  }
}
try {
  const native=(await reader.next()).value;
  frame=JSON.parse(native);
  const stream=frame.messages[0].createSurface.surfaceId.replace(/\.1$/,"");
  assert.equal(send("bad stream"),'{"error":"Stream"}');
  assert.equal(send("X".repeat(8193)),'{"error":"TooLong"}');
  assert.equal(send(stream),native);
  summary.equal++;
  const first=press("scout");
  await probe("{","Message");
  await probe(first.replace('"scout"','"south"'),"Choice");
  await probe(first.replace('"point":"p0"','"point":"p1"'),"Stale");
  await probe(first.replace('"name":"scout"','"name":"scout","name":"scout"'),"Message");
  await probe(first.padEnd(8192," "));
  await probe(first,"Stale");
  for(const lesson of ["clear","mist","gale"]) {
    await run(lesson);
    for(const side of ["south","north"]) {
      const counter={lesson,side,finished:0,onTime:0,baseline:side==="north"||lesson==="clear"?2:4};
      summary.outcomes.push(counter);
      assert.equal(frame.scene.open,lesson==="clear"?side:null);
      await explore(counter);
      while(frame.scene.delivered==null) await run("step");
      assert.equal(frame.scene.tick,counter.baseline);
      await run("reset");
      await run("next");
    }
  }
  for(const len of [8193,8194,1052672]){
    await probe(press("scout").padEnd(len," "),"TooLong");
  }
  const bounded=press("scout").padEnd(8192," ");
  await probe(bounded);
  assert.equal(frame.scene.tick,2);
  assert.equal(frame.receipt.requested,"scout");
  app.stdin.end(press("north").padEnd(8192," "));
  const nativeLast=(await reader.next()).value;
  assert.equal(send(press("north").padEnd(8192," ")),nativeLast);
  assert.equal(JSON.parse(nativeLast).scene.tick,3);
  summary.equal++;
  assert((await reader.next()).done);
  summary.includingLastLineWithoutLF=true;
  assert.equal(summary.equal,881);
  assert.equal(summary.byActor.human.count,60);
  assert.equal(summary.byActor.agent.count,6);
  assert.equal(summary.byActor.mixed.count,180);
  console.log("Matched",summary.equal,"native/WASM frames",summary.byActor);
} finally {
  app.stdin.end();
}
