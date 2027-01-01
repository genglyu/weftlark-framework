// Small local renderer for Board's trusted Basic Catalog output only.
// Clients using a full A2UI runtime can consume these messages directly.
const catalog = "https://a2ui.org/specification/v0_9/catalogs/basic/catalog.json";

export function basicClient(send) {
  let active;
  function check(ok) { if(!ok) throw new Error("Unsupported A2UI frame"); }
  function display(frame) {
    const {id, data, nodes}=frame;
    const done=new Set(), sections=new Map();
    function build(key) {
      const def=nodes.get(key);
      check(def&&!done.has(key));
      done.add(key);
      if(def.component==="Text"){
        const el=document.createElement(def.variant==="h3"?"h3":"span");
        const value=typeof def.text==="string"?def.text:data.get(def.text.path);
        check(typeof value==="string");
        el.textContent=value;
        return el;
      }
      if(def.component==="Column"){
        check(Array.isArray(def.children));
        const el=document.createElement("div");
        el.dataset.panel=key;
        for(const child of def.children)el.append(build(child));
        if(key.startsWith("panel."))sections.set(key.slice(6),el);
        return el;
      }
      check(def.component==="Button");
      const {name,context}=def.action.event;
      const el=document.createElement("button");
      el.type="button";el.dataset.action=name;
      el.append(build(def.child));
      el.onclick=()=>{
        if(active!==frame)return;
        send({version:"v0.9",action:{name,context,surfaceId:id,sourceComponentId:key,
          timestamp:new Date().toISOString()}});
      };
      return el;
    }
    const root=build("root");
    check(done.size===nodes.size);
    return {root,sections};
  }
  return {
    // A Board publish is a single atomic delivery. On loss, request a new full stream.
    receive(messages) {
      let next=null;
      const previous=active;
      active=null;
      let deleted=false;
      for(const m of messages) {
        check(m.version==="v0.9" && Object.keys(m).length===2);
        if(m.deleteSurface) {
          check(!next&&!deleted&&previous?.id===m.deleteSurface.surfaceId);
          deleted=true;
        }else if(m.createSurface) {
          check(!next&&(!previous||deleted)&&m.createSurface.catalogId===catalog);
          next={id:m.createSurface.surfaceId};
        }else if(m.updateDataModel) {
          const upd=m.updateDataModel;
          check(next&&next.id===upd.surfaceId&&upd.path==="/"&&!next.data);
          next.data=new Map(Object.entries(upd.value).map(([k,v])=>["/"+k,v]));
        }else{
          const upd=m.updateComponents;
          check(next&&upd&&next.id===upd.surfaceId&&!next.nodes);
          next.nodes=new Map(upd.components.map(c=>[c.id,c]));
          check(next.nodes.size===upd.components.length);
        }
      }
      if(!next)return null;
      const result=display(next);
      active=next;
      return result;
    },
    dispose(){active=null;}
  };
}
