// Open the actual portable kit with external resources disabled.
import { readFile } from "node:fs/promises";
import assert from "node:assert/strict";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { Box3, Color, LoadingManager, Vector3 } from "three";

const bytes = await readFile(process.argv[2]);
const manager = new LoadingManager();
manager.setURLModifier(() => { throw new Error("Unexpected external reference") });
const loader = new GLTFLoader(manager);
const {scene,parser} = await loader.parseAsync(
  bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength), ""
);
const names = ["Courier","Scout","Nest","Pine","Flag","Bridge_whole","Bridge_broken","Bridge_patched"];
assert.equal(parser.json.asset.version, "2.0");
assert.equal(parser.json.meshes.length, names.length);
assert.equal(scene.children.length, names.length);
assert.equal(new Set(scene.children.map(m=>m.geometry)).size, names.length);
assert(!parser.json.extensionsRequired?.length);
assert(parser.json.buffers.every(b=>b.uri===undefined));
assert(!parser.json.images?.length);
assert.deepEqual(new Set(scene.children.map(m=>m.name)), new Set(names));

let triangles = 0;
for (const mesh of scene.children) {
  assert(mesh.isMesh && !mesh.isInstancedMesh && !mesh.children.length && !mesh.geometry.index);
  assert(mesh.material.vertexColors);
  const {position,color,normal} = mesh.geometry.attributes;
  assert.equal(position.count, color.count);
  assert.equal(position.count, normal.count);
  assert.equal(position.count % 3, 0);
  assert.equal(color.itemSize, 3);
  assert(position.array.every(Number.isFinite));
  assert(color.array.every(ch=>Number.isFinite(ch) && ch>=0 && ch<=1));
  const shades = new Set(), c = new Color(), vec = new Vector3();
  for (let i=0; i<color.count; i++) {
    shades.add(c.fromBufferAttribute(color,i).getHexString());
    assert(Math.abs(vec.fromBufferAttribute(normal,i).length()-1)<1e-4);
  }
  assert(shades.size>=2);
  const size = new Box3().setFromObject(mesh).getSize(vec).toArray();
  assert(size.every(v=>v>0 && Number.isFinite(v)));
  triangles += position.count / 3;
}
console.log("Loaded", names.length, "standalone meshes with", triangles, "triangles");
