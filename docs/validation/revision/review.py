"""Render an offline command-space review from an independently audited run."""
from fractions import Fraction
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


def payload():
    failures = json.loads((HERE / "failures.json").read_text())
    params = {r["robot"]: r["old_params"] for r in failures}
    probes = {}
    for phase in (1, 2):
        for robot, u, v, x, y in json.loads((HERE / f"responses{phase}.json").read_text()):
            p = params[robot]
            pred = round(Fraction(p["xu"] * u + p["xv"] * v + p["x0"], 10000))
            probes.setdefault((phase, u, v), []).append(x - pred)
    cases = []
    audit = json.loads((HERE / "audit.json").read_text())
    for row in audit["cases"]:
        before, after = row["old"], row["new"]
        cases.append(dict(robot=row["robot"], index=row["index"], target=row["target"],
                          feasible=row["feasible"], old=before["command"], oldPos=before["position"],
                          new=after["command"], newPos=after["position"],
                          outcome=after["outcome"], error=after["error"]))
    if len(cases) != 22 or sum(map(len, probes.values())) != 64:
        raise ValueError("unexpected trial set")
    return dict(cases=cases, probes=[[*point, diffs] for point, diffs in probes.items()],
                summary=audit["groups"])


PAGE = r"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>织翎 · 从 22 次定位失败再学习</title>
<style>
*{box-sizing:border-box}body{background:#f6f6f1;color:#172c31;font:15px/1.6 system-ui,sans-serif;margin:0}
main{max-width:1080px;margin:auto;padding:32px 22px}h1{font-size:clamp(24px,4vw,38px);margin:.2em 0}h2{font-size:18px;margin:6px 0 14px}
small,.muted{color:#516266}header small{letter-spacing:.11em;font-weight:650}p{margin:8px 0 18px}
section{background:white;border:1px solid #d4ddd6;border-radius:12px;padding:18px;margin:18px 0}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:25px}label{display:inline-block;margin-right:10px;cursor:pointer}
input{accent-color:#116d68}svg{width:100%;display:block;max-height:480px}svg text{font:12px system-ui;fill:#516266}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;white-space:nowrap}td,th{padding:7px 9px;border-bottom:1px solid #e4e9e6;text-align:right}
td:first-child,th:first-child{text-align:left}th{font-size:13px;color:#4c6466;background:white;position:sticky;top:0}
.scroll{overflow:auto;max-height:364px}button{font:inherit;color:#116d68;background:none;border:0;padding:0;cursor:pointer;text-decoration:underline}
#rows tr{cursor:pointer}#rows tr:hover,#rows tr.active{background:#e3f3ee}.good{color:#00695c}.loss{color:#b43822}
#detail{background:#f3f6f5;padding:12px;border-radius:6px;min-height:85px;margin:14px 0 0}#legend{font-size:13px}
@media(max-width:800px){.grid{grid-template-columns:1fr}main{padding:15px 10px}section{padding:13px}td,th{padding:6px}}
</style>
<main><header><small>WEFTLARK　 /　离线滑台实验　 /　02</small>
<h1>从 22 次定位失败再学习</h1>
<p id="intro"></p></header>
<section class="grid"><div><h2>补测点与旧命令</h2>
<label><input type="checkbox" id="one" checked>第一轮</label>
<label><input type="checkbox" id="two" checked>第二轮</label>
<label><input type="checkbox" id="truth">揭示实际变化区域</label>
<svg id="map" viewBox="0 0 460 444" aria-label="横纵轴是两维输入命令 u 和 v"></svg>
<div id="legend"><span class="loss">● 横向残差超过 4</span>　<span class="good">● 未超过 4</span>　× 旧失败命令<br>
圆点与方点分别表示两轮补测。颜色按两台机器的平均横向残差绝对值显示。选中记录后，连线从旧命令指向新命令。</div>
</div><div><h2>选择一条失败记录</h2>
<div class="scroll"><table><thead><tr><th>机体 · 序号</th><th>旧命令</th><th>新命令</th><th>结果</th></tr></thead><tbody id="rows"></tbody></table></div>
<div id="detail" aria-live="polite"></div><small>序号从 0 开始。位置为仿真真值，作者只能看到带噪读数。</small></div></section>
<section><h2>原版与新版逐目标配对</h2><div class="scroll"><table><thead><tr><th>条件</th><th>目标</th><th>原版成功</th><th>新版成功</th><th>挽回</th><th>退步</th><th>新版未发</th></tr></thead><tbody id="groups"></tbody></table></div>
<p class="muted">退步包含原来能完成、现在不再发出命令的任务。同一批机器在不同条件下使用相同目标，各行不能当作独立批次相加。仅作离线比较。</p></section></main>
<script>
const data=__DATA__, el=id=>document.getElementById(id), point=p=>p?"("+p.join(", ")+")":"未发";
const names=["原机 · 未改变","原机 · 原失败条件","新机 · 未改变","新机 · 同类变化","新机 · 区域平移","新机 · 偏差反向"];
const labels={success:"挽回",failure:"偏差超限",reject:"拒绝",unknown:"未知"};
const conditions=["original.clean","original.changed","fresh.clean","fresh.changed","fresh.shifted","fresh.negative"];
for(const [i,key] of conditions.entries()){
 const g=data.summary[key], n=g.new;
 el("groups").insertAdjacentHTML("beforeend","<tr>"+[names[i],g.targets,g.old.success||0,n.success||0,g.paired.recovered||0,g.paired.regressed||0,(n.reject||0)+(n.unknown||0)].map(x=>"<td>"+x+"</td>").join("")+"</tr>");
}
const original=data.summary["original.changed"].paired;
el("intro").textContent="在原来失败的 22 项中挽回 "+original.recovered+" 项。同期成功的 410 项中有 "+original.regressed+" 项退步。";
let selected=0;
function draw(){
 const x=u=>42+4*(u+35),y=v=>407-4*(v+35), p=data.cases[selected];
 let svg='<defs><marker id="a" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto"><path d="M0 0L6 3L0 6Z" fill="#1551a4"/></marker></defs>';
 if(el("truth").checked)svg+='<rect x="'+x(14.5)+'" y="'+y(45.5)+'" width="124" height="124" fill="#fff1d3" stroke="#bb7b26" stroke-dasharray="4 3"/>';
 for(let n=-30;n<=60;n+=10){
  svg+='<path d="M'+x(n)+' 7V407M42 '+y(n)+'H442" stroke="'+(n===0?"#859b9d":"#dfe6e5")+'"/><text x="'+x(n)+'" y="425" text-anchor="middle">'+n+'</text><text x="30" y="'+(y(n)+4)+'" text-anchor="end">'+n+'</text>';
 }
 svg+='<text x="435" y="425">u</text><text x="19" y="15">v</text>';
 for(const [phase,u,v,ds] of data.probes){
  if(!el(phase===1?"one":"two").checked)continue;
  const color=Math.abs(ds.reduce((a,b)=>a+b,0)/ds.length)>4?"#c74828":"#087e71";
  svg+='<g transform="translate('+x(u)+' '+y(v)+')" fill="'+color+'"><title>'+point([u,v])+'　横向残差 '+ds.join(" / ")+'</title>'+(phase===1?'<circle r="4.7"/>':'<rect x="-4" y="-4" width="8" height="8"/>')+'</g>';
 }
 for(const c of data.cases)svg+='<path d="M-3 -3L3 3M-3 3L3 -3" transform="translate('+x(c.old[0])+' '+y(c.old[1])+')" stroke="#28383c" stroke-width="1.5"/>';
 const a=x(p.old[0]),b=y(p.old[1]);
 svg+='<circle cx="'+a+'" cy="'+b+'" r="7" fill="none" stroke="#1551a4" stroke-width="2"/>';
 if(p.new)svg+='<path d="M'+a+' '+b+'L'+x(p.new[0])+' '+y(p.new[1])+'" stroke="#1551a4" stroke-width="2.5" marker-end="url(#a)"/>';
 el("map").innerHTML=svg;
 el("detail").textContent=p.robot+" · "+p.index+"　目标 "+point(p.target)+"。原位置 "+point(p.oldPos)+"。"+(p.new?"新位置 "+point(p.newPos)+"，最大轴向偏差 "+p.error+"。":"新版没有发出命令。")+(p.feasible?"容差内有解。":"穷举全部合法命令，容差内无解。");
 Array.from(el("rows").children).forEach((r,i)=>r.classList.toggle("active",i===selected));
}
data.cases.forEach((c,i)=>{
 const tr=el("rows").insertRow(),b=document.createElement("button");
 b.textContent=c.robot+" · "+c.index;tr.insertCell().append(b);tr.insertCell().textContent=point(c.old);tr.insertCell().textContent=point(c.new);
 const state=tr.insertCell();state.textContent=labels[c.outcome];state.className=c.outcome==="success"?"good":"loss";
 tr.onclick=()=>{selected=i;draw()};
});
for(const id of ["one","two","truth"])el(id).onchange=draw;
draw();
</script></html>"""


if __name__ == "__main__":
    if len(sys.argv) != 1:
        sys.exit("usage: review.py")
    data = json.dumps(payload(), separators=(",", ":")).replace("<", "\\u003c")
    print(PAGE.replace("__DATA__", data))
