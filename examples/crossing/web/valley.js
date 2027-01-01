// Pure presentation. Hidden routes and simulation rules never enter this module.
import * as T from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { bake, bird, bridge, conifer, flag, group, nest, part } from "./assets.js";

const places = {dock:[-5.94,0],north:[0,-3.13],south:[0,3.13],nest:[5.94,0]};
const TAU=2*Math.PI;
function randomSequence(){
  let s=891;
  return ()=>{ s=(Math.imul(s,1664525)+1013904223)>>>0;return s/4294967296; };
}

function terrain(scene){
  const rnd=randomSequence();
  const staticMap=group(scene);
  const water=new T.PlaneGeometry(110,86,84,68);
  const verts=water.attributes.position;
  for(let i=0;i<verts.count;i++)verts.setXYZ(i,verts.getX(i)+rnd()*.52,verts.getY(i)+rnd()*.45,rnd()*.064);
  water.computeVertexNormals();
  const river=new T.Mesh(water,new T.MeshStandardMaterial({color:0x52c4c3,flatShading:true,roughness:.77}));
  river.rotation.x=-Math.PI/2;river.position.y=-.74;river.receiveShadow=true;
  scene.add(river);
  for(let i=0;i<170;i++){
    const x=(rnd()-.5)*29,z=(rnd()-.55)*24;
    part(staticMap,"box",i%3?0x99e6d7:0x47aead,x,-.651,z,.15+rnd()*.67,.014,.018+rnd()*.03,0,-.17);
  }

  function island(x,z,r,high=0){
    const g=group(staticMap,x,high,z);
    const colors=[0x59645e,0x747864,0x867a67,0x977864,0x727567,0x9d8569];
    part(g,"pole",0x695f51,0,-.21,0,1.89*r,1.97,1.89*r);
    for(let i=0;i<13;i++){
      const t=i/13*TAU,f=r*(.77+rnd()*.05);
      part(g,"rock",colors[i%colors.length],f*Math.cos(t),-.17,f*Math.sin(t),r*.33,1.09+rnd()*.24,r*.35,0,rnd());
      if(i%3===0)part(g,"stone",0xa39977,Math.cos(t)*r*1.22,-.63,Math.sin(t)*r*1.22,.29,.35,.41);
    }
    part(g,"pole",0x5c9649,0,.741,0,2.155*r,.32,2.155*r,0,.31);
    part(g,"pole",0x98bf4e,0,.887,0,2.08*r,.165,2.08*r,0,.31);
    part(g,"ring",0xb7efcb,0,-.602-high,0,1.131*r,1.13*r,1.13*r,-Math.PI/2);
    for(let i=0;i<15;i++){
      const t=rnd()*TAU;
      const f=r*(.77+rnd()*.19),u=f*Math.cos(t),v=f*Math.sin(t);
      if(Math.abs(v)<.53)continue;
      for(let j=0;j<3;j++)part(g,"cone",j%2?0x589941:0xbcd54c,u+.06*j,1.049,v,.07,.15+rnd()*.22,.052,0,0,(1-j)*.46);
      if(i%4===0)part(g,"rock",0xffd466,u,1.226,v,.079,.077,.09);
    }
    return g;
  }
  for(const [name,[x,z]] of Object.entries(places)){
    const big=!!x, r=big?2.07:1.76, g=island(x,z,r);
    part(g,"pole",0xd4ae65,0,.987,0,2.36,.09,2.36,0,.1);
    part(g,"pole",0xf8d992,0,1.016,0,2.25,.061,2.25,0,.1);
    if(name==="dock"){
      conifer(g,-1.09,.9,-.77,1.19);
      conifer(g,-1.46,.9,.22,.68,1);
      part(g,"box",0xb7773e,-.88,1.24,1,.57,.55,.53);
      part(g,"box",0xffca72,-.89,1.46,1,.61,.068,.56);
      part(g,"box",0x815035,-.86,1.26,1,.095,.615,.58);
    }else if(name==="nest"){
      conifer(g,1,.87,-.75,1.22,2);
      conifer(g,1.56,.88,.16,.8,1);
      nest(g,.38,1.04,.15);
      flag(g,.37,.96,-1.26,0xeb6233);
    }else{
      const sign=Math.sign(z);
      conifer(g,-.63,.92,sign*1.22,.74,sign>0?2:0);
      if(sign<0)conifer(g,.01,.9,-1.45,.49,1);
      flag(g,.63,.96,sign*1.05,sign<0?0x267ba0:0xe88f29);
    }
  }
  for(const [x,z,r,y] of [[-10,-5,2.9,.6],[9.6,-6.97,3.2,1.45],[-4,-10,2.24,.3],
      [3.8,-11.6,3.39,1.8],[-11,6,3.5,.4],[12,6,3.2,.1],[2,12,2.3,.29],[-6.5,11,3.1,0]]){
    const g=island(x,z,r,y);
    for(let i=0;i<7;i++){
      const a=i*2.4,u=rnd()*r*.69;
      conifer(g,u*Math.cos(a),.9,u*Math.sin(a),.56+rnd()*1.17,i%3);
    }
  }
  for(let i=0;i<37;i++){
    const x=(rnd()-.5)*25,z=(rnd()-.5)*18;
    if(Object.values(places).some(([a,b])=>Math.hypot(a-x,b-z)<2.6))continue;
    part(staticMap,"rock",i%2?0x77918a:0x638285,x,-.76,z,.19+rnd()*.45,.14+rnd()*.51,.18+rnd()*.34,0,rnd());
  }
  bake(staticMap);
}

function mistBank(p,x,z){
  const g=group(p,x,1.22,z);
  const rnd=randomSequence();
  for(let i=0;i<14;i++){
    const x=(rnd()-.5)*2.79;
    part(g,"rock",i%3?0xe7f5ed:0xd4eaea,x,rnd()*.57,(rnd()-.5)*1.18,.89,.65,.824,0,x);
  }
  return bake(g);
}

export function createValley(el,markers,onLoss){
  const reduced=matchMedia("(prefers-reduced-motion: reduce)").matches;
  const canvas=document.createElement("canvas");
  const context=canvas.getContext("webgl2",{antialias:true,alpha:false,powerPreference:"low-power"});
  if(!context)return null;
  const renderer=new T.WebGLRenderer({canvas,context});
  renderer.setPixelRatio(Math.min(2,devicePixelRatio));
  renderer.shadowMap.enabled=true;
  renderer.shadowMap.type=T.PCFSoftShadowMap;
  renderer.domElement.setAttribute("aria-label","河谷三维模型。拖动旋转，滚轮缩放，双击复位");
  el.prepend(renderer.domElement);
  const scene=new T.Scene();
  scene.background=new T.Color(0xb0e1de);
  scene.fog=new T.Fog(0xb5e2de,30,49);
  scene.add(new T.HemisphereLight(0xfff7e7,0x8ebec8,1.99));
  const sun=new T.DirectionalLight(0xffefcf,2.36);
  sun.position.set(-8,16,7);
  sun.castShadow=true;
  sun.shadow.mapSize.set(1536,1536);
  Object.assign(sun.shadow.camera,{left:-14,right:14,bottom:-14,top:14,near:1,far:44});
  sun.shadow.normalBias=.022;
  sun.shadow.bias=-.00025;
  scene.add(sun);
  terrain(scene);
  const bridges={};
  for(const side of ["north","south"]){
    bridge(scene,places.dock,places[side]);
    const [x,z]=places[side];
    bridges[side]={fog:mistBank(scene,(x+places.nest[0])*.5,z*.5)};
    for(const kind of ["whole","broken","patched"])bridges[side][kind]=bridge(scene,places[side],places.nest,kind);
  }
  const main=bird(scene), scout=bird(scene,true);
  main.root.scale.setScalar(1.12);
  const camera=new T.OrthographicCamera(-10,10,6,-6,.1,90);
  const controls=new OrbitControls(camera,renderer.domElement);
  controls.enablePan=false;
  controls.enableDamping=false;
  controls.minPolarAngle=.018;controls.maxPolarAngle=1.34;
  controls.minZoom=.76;controls.maxZoom=2.45;
  const focus=new T.Vector3(0,.79,0);
  const anchors={north:[0,2.15,-3.13],south:[0,2.09,3.13],dock:[-5.94,3.16,0],nest:[6,2.93,0]};
  function paint(){
    renderer.render(scene,camera);
    for(const [name,el] of Object.entries(markers)){
      const point=new T.Vector3(...anchors[name]).project(camera);
      el.style.left=(point.x+1)*50+"%";el.style.top=(1-point.y)*50+"%";
      el.hidden=Math.abs(point.x)>.84||Math.abs(point.y)>.91;
    }
  }
  function resize(){
    const w=el.clientWidth,h=el.clientHeight, ratio=w/h;
    const span=Math.max(9.15,6.14*ratio);
    renderer.setSize(w,h,false);
    Object.assign(camera,{left:-span,right:span,top:span/ratio,bottom:-span/ratio});
    camera.updateProjectionMatrix();
    paint();
  }
  function preset(high=false){
    controls.target.copy(focus);
    camera.position.set(...(high?[0,29,1.5]:[4,17,22]));
    camera.zoom=1;camera.updateProjectionMatrix();
    controls.update();paint();
  }
  controls.addEventListener("change",paint);
  renderer.domElement.ondblclick=()=>preset();
  const observer=new ResizeObserver(resize);
  observer.observe(el);
  preset();resize();
  let prior,animation;
  canvas.addEventListener("webglcontextlost",()=>{
    cancelAnimationFrame(animation);
    observer.disconnect();
    controls.dispose();
    renderer.dispose();
    onLoss();
  },{once:true});
  function update(s){
    for(const [side,models] of Object.entries(bridges)){
      const via=s.side||s.path;
      const kind=s.open===null?"fog":s.open===side?"whole":
        (s.fixed || (s.equipped && s.place!=="dock")) && via===side?"patched":"broken";
      for(const [id,g] of Object.entries(models))g.visible=id===kind;
    }
    const [x,z]=places[s.side||s.place];
    const dest=new T.Vector3(x-(s.place==="nest" ? .75 : 0),1.05,z+.16);
    const target=s.scouted ? new T.Vector3(-.12,1.07,-3.19):new T.Vector3(-5.21,1.09,-.95);
    if(s.side==="north"&&s.scouted)target.x+=1.05;
    const start=prior?main.root.position.clone():dest;
    const from=prior?scout.root.position.clone():target;
    main.kit.visible=s.equipped && s.place==="dock";
    main.parcel.visible=s.place!=="nest";
    const time=performance.now();
    const move=!reduced&&prior&&s.tick>prior.tick;
    prior=s;
    cancelAnimationFrame(animation);
    function draw(now){
      const u=move?Math.min(1,(now-time)/500):1, t=u*u*(3-2*u);
      main.root.position.lerpVectors(start,dest,t);
      scout.root.position.lerpVectors(from,target,t);
      main.root.rotation.y=Math.atan2(start.z-dest.z,dest.x-start.x)*(1-t)-.51*t;
      main.root.position.y+=Math.min(1,start.distanceTo(dest))*.5*Math.abs(Math.sin(t*Math.PI*3));
      scout.root.position.y+=Math.min(1,from.distanceTo(target))*1.54*Math.sin(t*Math.PI);
      paint();
      if(u<1)animation=requestAnimationFrame(draw);
    }
    draw(time);
  }
  return {update,preset,zoom(factor){
    camera.zoom=T.MathUtils.clamp(camera.zoom*factor,controls.minZoom,controls.maxZoom);
    camera.updateProjectionMatrix();paint();
  }};
}
