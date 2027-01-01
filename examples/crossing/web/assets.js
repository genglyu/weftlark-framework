// Reusable, low-poly parts. Models are assembled in local coordinates, Y up.
// Static parts sharing geometry and material are batched by instancing.
import * as T from "three";

const geo = {
  rock: new T.DodecahedronGeometry(1,0), stone: new T.IcosahedronGeometry(1,0),
  round: new T.SphereGeometry(1,12,8), box: new T.BoxGeometry(),
  pole: new T.CylinderGeometry(.5,.5,1,8),
  cone: new T.ConeGeometry(1,1,8),
  rim: new T.TorusGeometry(1,.042,5,32),
  ring: new T.TorusGeometry(1,.012,4,30)
};
const mats = new Map();
function material(color){
  if(!mats.has(color)) mats.set(color,new T.MeshStandardMaterial({color,flatShading:true,roughness:.95}));
  return mats.get(color);
}
export function group(parent,x=0,y=0,z=0){
  const g=new T.Group();
  g.position.set(x,y,z);parent.add(g);return g;
}
export function part(parent,shape,color,x,y,z,w,h,d,rx=0,ry=0,rz=0){
  const m=new T.Mesh(geo[shape],material(color));
  m.position.set(x,y,z);m.scale.set(w,h,d);m.rotation.set(rx,ry,rz);
  m.castShadow=true;m.receiveShadow=true;parent.add(m);
  return m;
}
export function beam(p,a,b,width,color,shape="pole"){
  const v=new T.Vector3(...a),u=new T.Vector3(...b),mid=v.clone().lerp(u,.5);
  const obj=part(p,shape,color,mid.x,mid.y,mid.z,width,v.distanceTo(u),width);
  obj.quaternion.setFromUnitVectors(new T.Vector3(0,1,0),u.sub(v).normalize());
  return obj;
}

export function bake(g){
  g.updateWorldMatrix(true,true);
  const inv=g.matrixWorld.clone().invert(), sets=new Map();
  g.traverse(o=>{
    if(!o.isMesh)return;
    const type=o.geometry;
    if(!sets.has(type))sets.set(type,[]);
    sets.get(type).push(o);
  });
  g.clear();
  for(const [shape,parts] of sets){
    const im=new T.InstancedMesh(shape,material(0xffffff),parts.length);
    parts.forEach((p,i)=>{
      im.setColorAt(i,p.material.color);
      im.setMatrixAt(i,new T.Matrix4().multiplyMatrices(inv,p.matrixWorld));
    });
    im.castShadow=im.receiveShadow=true;
    g.add(im);
  }
  return g;
}

export function conifer(p,x,y,z,size,tone=0){
  const g=group(p,x,y,z);
  g.scale.setScalar(size);
  part(g,"pole",0x86573e,0,.45,0,.18,1,.18);
  const greens=[[0x186b55,0x23815d,0x459863],[0x2e795b,0x429451,0x79ad4c],[0x235e54,0x207462,0x499674]][tone%3];
  for(let i=0;i<3;i++)
    part(g,"cone",greens[i],0,.84+i*.43,0,.62-i*.1,1.06-i*.06,.62-i*.1,0,.5*i);
  return g;
}

export function bird(parent,scout=false){
  const root=group(parent),g=group(root,0,.57,0);
  const back=scout?0xc66a27:0x164f59;
  const body=scout?0xf5ad38:0x188482;
  const wing=scout?0xd47829:0x106570;
  for(const z of [-.14,.14]){
    part(g,"pole",0xd87b30,0,-.39,z,.094,.31,.094);
    part(g,"box",0xe49234,.07,-.52,z,.26,.075,.14);
  }
  part(g,"round",body,0,0,0,.54,.48,.415);
  part(g,"round",0xffedbb,.19,-.05,0,.398,.415,.36);
  part(g,"round",back,.22,.34,0,.476,.4,.415);
  part(g,"round",body,.205,.40,0,.459,.36,.408);
  for(const z of [-1,1]){
    part(g,"round",wing,-.15,.02,.345*z,.455,.28,.145,0,0,.35);
    part(g,"rock",body,-.31,.087,.44*z,.297,.124,.07,0,0,.37);
    part(g,"round",0xfff3d3,.432,.31,.29*z,.213,.178,.09,0,z*.58);
    part(g,"round",0x152932,.506,.352,.371*z,.086,.102,.05,0,z*.58);
    part(g,"round",0xffffff,.549,.393,.407*z,.028,.029,.021);
    part(g,"rock",back,-.60,.10,.105*z,.39,.09,.145,0,z*.18,-.31);
  }
  part(g,"cone",0xf79727,.777,.274,0,.155,.32,.161,0,0,-Math.PI/2);
  part(g,"rock",back,.063,.74,0,.23,.058,.074,0,0,-.33);
  if(scout)part(g,"rock",0xffd254,.046,.815,0,.204,.05,.063,0,0,-.54);
  const kit=group(root,-.31,1.03,0);
  for(const z of [-.13,0,.13])part(kit,"box",0xc88846,0,0,z,.79,.10,.12);
  for(const x of [-.17,.17])part(kit,"box",0x78402c,x,.006,0,.075,.13,.42);
  kit.visible=false;
  const parcel=group(root,-.14,.48,.467);
  part(parcel,"box",0xac5523,0,0,0,.45,.3,.13);
  part(parcel,"box",0xffb247,0,.058,.031,.461,.176,.135);
  part(parcel,"box",0xffebae,0,0,.10,.07,.29,.025);
  parcel.visible=!scout;
  if(scout)root.scale.setScalar(.65);
  bake(g);
  return {root,body:g,kit,parcel};
}

export function nest(p,x,y,z){
  const g=group(p,x,y,z);
  part(g,"pole",0x65432a,0,.12,0,1.32,.25,1.32);
  for(let ring=0;ring<3;ring++)for(let i=0;i<11;i++){
    const t=i*Math.PI*2/11+ring*.46,r=.64+.07*ring;
    part(g,"box",[0xbc6a33,0xe1a04d,0x9e542e,0xf4c372][(i+ring)%4],
      r*Math.cos(t),.12+ring*.127,r*Math.sin(t),.18,.14,.67,.13,-t,.09);
  }
  for(let i=-1;i<=1;i++)
    part(g,"round",0xffefbd,.27*i,.414,.08-Math.abs(i)*.14,.188,.26,.177,0,0,i*.22);
}

export function flag(p,x,y,z,color){
  const mast=group(p,x,y,z);
  part(mast,"pole",0x7c5133,0,.966,0,.092,1.94,.092);
  part(mast,"round",0xffd08a,0,1.974,0,.085,.085,.085);
  part(mast,"box",color,.269,1.65,.009,.55,.376,.039,0,-.12);
  part(mast,"box",color,.641,1.637,.012,.25,.346,.039,0,.35);
  part(mast,"box",0xfff6cc,.139,1.65,.02,.073,.376,.052);
}

export function bridge(p,from,to,damage="whole"){
  const dx=to[0]-from[0],dz=to[1]-from[1],len=Math.hypot(dx,dz)-2.74;
  const g=group(p,(from[0]+to[0])/2,1.03,(from[1]+to[1])/2);
  g.rotation.y=-Math.atan2(dz,dx);
  const count=Math.ceil(len/.36);
  const broken=damage==="broken";
  for(let i=0;i<count;i++){
    const t=(i+.5)/count;
    if(broken && Math.abs(t-.5)<.224)continue;
    const patch=damage==="patched" && Math.abs(t-.5)<.236;
    const tilt=broken && Math.abs(t-.5)<.31 ? Math.sign(t-.5)*.68 : .025*Math.sin(i*3);
    part(g,"box",patch?0xf2b131:[0xcf8553,0xf2ae68,0xe69b59][i%3],
      (t-.5)*len,-.095*Math.sin(t*Math.PI),0,len/count*.93,.132,1.13+.05*Math.cos(i),0,.02*Math.cos(i*5),tilt);
  }
  for(const z of [-.52,.52]){
    for(const sign of [-1,1]){
      const x=sign*(len*.5-.2);
      part(g,"pole",0x75432c,x,.176,z,.145,.868,.145);
      part(g,"pole",0xf8d894,x,.45,z,.164,.115,.164);
      beam(g,[x,.45,z],[broken?sign*.69:0,broken?-.46:.235,z],.05,0x85552f);
      beam(g,[x,-.046,z],[broken?sign*.76:0,-.21,z],.122,0x78452e);
    }
  }
  return bake(g);
}
