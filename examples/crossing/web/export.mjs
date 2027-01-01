// Build a portable parts library from the same mesh factories.
// Each named object gets ordinary triangles and vertex colors. No instancing
// extension, image, browser or running simulation is required by the importer.
import { writeFile } from "node:fs/promises";
import * as T from "three";
import { GLTFExporter } from "three/addons/exporters/GLTFExporter.js";
import { bird, bridge, conifer, flag, nest } from "./assets.js";

const dest = process.argv[2];
if (!dest) throw new Error("node export.mjs grove.glb");

// Three's binary writer uses the browser's FileReader for its two Blob reads.
globalThis.FileReader ??= class {
  async readAsArrayBuffer(blob) {
    this.result = await blob.arrayBuffer();
    this.onloadend();
  }
};

const library = new T.Scene();
const finish = new T.MeshStandardMaterial({vertexColors:true, roughness:.95});
function asset(name, x, z, assemble) {
  const model = new T.Group();
  assemble(model);
  model.updateMatrixWorld();
  const positions = [], colors = [];
  const matrix = new T.Matrix4(), color = new T.Color(), v = new T.Vector3();
  model.traverseVisible(m => {
    if (!m.isMesh) return;
    const {index, attributes:{position}} = m.geometry;
    for (let i=0; i<(m.isInstancedMesh ? m.count : 1); i++) {
      if (m.isInstancedMesh) {
        m.getMatrixAt(i, matrix);
        matrix.premultiply(m.matrixWorld);
        m.getColorAt(i, color);
        color.multiply(m.material.color);
      } else {
        matrix.copy(m.matrixWorld);
        color.copy(m.material.color);
      }
      for (let k=0; k<(index?.count ?? position.count); k++) {
        v.fromBufferAttribute(position, index ? index.getX(k) : k).applyMatrix4(matrix);
        positions.push(v.x, v.y, v.z);
        colors.push(color.r, color.g, color.b);
      }
    }
  });
  const geometry = new T.BufferGeometry();
  geometry.setAttribute("position", new T.Float32BufferAttribute(positions, 3));
  geometry.setAttribute("color", new T.Float32BufferAttribute(colors, 3));
  geometry.computeVertexNormals();
  const mesh = new T.Mesh(geometry, finish);
  mesh.name = name;
  mesh.position.set(x, 0, z);
  library.add(mesh);
}

asset("Courier", -4, 0, p => bird(p));
asset("Scout", -2, 0, p => bird(p, true));
asset("Nest", 0, 0, p => nest(p,0,0,0));
asset("Pine", 2, 0, p => conifer(p,0,0,0,1));
asset("Flag", 4, 0, p => flag(p,0,0,0,0xe88f29));
for (const [i, kind] of ["whole","broken","patched"].entries()) {
  asset("Bridge_"+kind, 0, 2.4+2*i, p => {
    const root = bridge(p, [-3.36,0], [3.36,0], kind);
    root.position.y = 0;
  });
}
const bytes = await new GLTFExporter().parseAsync(library, {binary:true});
await writeFile(dest, new Uint8Array(bytes));
