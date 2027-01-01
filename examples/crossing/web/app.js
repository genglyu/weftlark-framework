import { basicClient } from "../../../crates/view/web/basic.mjs";
import { createValley } from "./valley.js";

const by=id=>document.getElementById(id);
const ids=["north","south","dock","nest"];
const scenes={
  clear:"桥面清晰可见。织鸟要在 2 拍内把包裹送到巢台，选对路就能赶上。",
  mist:"两条路只有一座桥完好。3 拍内把包裹送到巢台。你可以先探路，也可以直接出发。",
  gale:"逆风让侦察多花一拍，交付期限仍是 3 拍。出发前还可以带上折叠桥。"
};
let valley=null, packet=null, timer=null, automatic=false;
const events=[];
const byAction=name=>document.querySelector('aside button[data-action="'+name+'"]');

function fail(message){
  pause();by("error").textContent=message;by("error").hidden=false;
}
function pause(){
  clearTimeout(timer);timer=null;
  const play=by("play");if(play)play.textContent="连续推演";
}
function schedule(){
  pause();
  if(packet?.scene.delivered!==null)return;
  by("play").textContent="暂停";
  timer=setTimeout(()=>{
    timer=null;automatic=true;
    try{byAction("step")?.click();}finally{automatic=false;}
  },940);
}
function bars(label,rows){
  const line=document.createElement("div");line.className="lane";
  const name=document.createElement("b");name.textContent=label;line.append(name);
  const events=document.createElement("div");events.className="events";line.append(events);
  if(!rows?.length){
    events.classList.add("empty");
    events.textContent=rows?"还在出发台":"送达后显示同起点的原策略";
  }
  for(const row of rows||[]){
    const step=document.createElement("div");step.className="event "+row.actor;
    const who=row.actor==="agent"?"原策略":"人工";
    step.textContent=row.label;
    const tag=document.createElement("small");tag.textContent=who+" · "+row.start+"–"+row.end+" 拍";
    step.append(tag);events.append(step);
  }
  return line;
}
function state(s){
  const done=s.delivered!==null;
  by("story").textContent=scenes[s.lesson];
  by("seat").textContent=done?"已结束":"等待决定";
  by("branch").textContent="分支 "+String(s.branch).padStart(2,"0");
  for(const d of ["north","south"]){
    const button=by(d), trigger=byAction(d);
    const repaired=(s.fixed||s.equipped&&s.place!=="dock")&&(s.side||s.path)===d;
    button.textContent=(d==="north"?"北岸":"南岸")+" · "+
      (!s.open?"未知":s.open===d?"畅通":repaired?"已补桥":"断桥");
    button.disabled=!trigger;
    button.onclick=()=>trigger?.click();
    button.classList.toggle("blocked",!!s.open&&s.open!==d&&!repaired);
  }
  for(const tab of by("lessons").querySelectorAll("button"))
    tab.setAttribute("aria-pressed",String(tab.dataset.action===s.lesson));
  by("metric").textContent=s.history.length+" 次决定 · "+s.history.filter(r=>r.actor==="human").length+" 次人工选择";
  by("timeline").replaceChildren(bars("本次",s.history),bars("原策略",s.comparison?.history));
  by("choices").hidden=done;
  by("result").hidden=!done;
  if(done){
    const delta=s.comparison.tick-s.tick;
    by("result").classList.toggle("late",!s.delivered);
    by("result").textContent=delta===0?"两条分支用时相同":"本次比原策略"+(delta>0?"快 ":"慢 ")+Math.abs(delta)+" 拍";
    by("note").textContent=s.history.some(r=>r.actor==="human")?"从首次人工选择前的同一状态继续原策略，保留已经花掉的时间。":"本次全部由原策略完成。退回一步可以试试另一种选择。";
  }else by("note").textContent="选择一个动作即可介入。每次选择保留此前状态和剩余时间。";
  by("observer").classList.toggle("late",s.delivered===false);
  valley?.update(s);
}
function install({sections}){
  for(const name of ["lessons","observer","choices","transport","other"])by(name).replaceChildren();
  for(const [id,el] of sections){
    const mount=["lessons","observer","choices","transport"].includes(id)?by(id):by("other");
    mount.append(el);
  }
  const step=byAction("step");
  if(step){
    const button=document.createElement("button");
    button.id="play";button.textContent="连续推演";button.onclick=()=>timer!==null?pause():schedule();
    step.after(button);
  }
}
async function start(){
  const bytes=Uint8Array.from(atob(by("guest").textContent.trim()),c=>c.charCodeAt(0));
  const {instance}=await WebAssembly.instantiate(bytes,{});
  const wasm=instance.exports;
  const dispatch=value=>{
    for(const b of new TextEncoder().encode(value))wasm.append(b);
    const address=wasm.dispatch();
    return JSON.parse(new TextDecoder().decode(new Uint8Array(wasm.memory.buffer,address,wasm.output_len())));
  };
  const stream="local."+crypto.randomUUID();
  const client=basicClient(action=>{
    pause();
    const next=dispatch(JSON.stringify(action));
    if(next.error){fail("操作未受理 · "+next.error);return;}
    show(next,action);
    if(automatic)schedule();
  });
  function show(frame,input){
    packet=frame;
    const prior=document.activeElement?.dataset.action;
    events.push({input,frame});
    install(client.receive(frame.messages));
    state(frame.scene);
    if(prior)document.querySelector('button[data-action="'+prior+'"]')?.focus({preventScroll:true});
  }
  function textOnly(){
    pause();
    valley=null;
    by("map").querySelector("canvas")?.remove();
    for(const id of ids)by(id).hidden=true;
    by("fallback").hidden=false;
    document.querySelector(".maptools").hidden=true;
  }
  try{
    valley=createValley(by("map"),Object.fromEntries(ids.map(id=>[id,by(id)])),textOnly);
  }catch(e){
    console.warn("3D scene unavailable",e);
  }
  if(!valley)textOnly();
  by("above").onclick=()=>valley?.preset(true);
  by("resetCamera").onclick=()=>valley?.preset();
  by("in").onclick=()=>valley?.zoom(1.18);
  by("out").onclick=()=>valley?.zoom(1/1.18);
  document.addEventListener("visibilitychange",()=>{if(document.hidden)pause()});
  show(dispatch(stream),null);
  by("save").disabled=false;
  by("save").onclick=()=>{
    pause();
    const url=URL.createObjectURL(new Blob([JSON.stringify({stream,version:1,events},null,2)],{type:"application/json"}));
    const a=document.createElement("a");a.href=url;a.download="grove-crossing.json";a.click();
    setTimeout(()=>URL.revokeObjectURL(url),5000);
  };
}
start().catch(e=>fail("推演器初始化失败 · "+e.message));
