const assert = require('node:assert/strict');
const fs = require('node:fs');
const [x, expected] = JSON.parse(fs.readFileSync('data.json'));
for (const path of process.argv.slice(2)) {
  const mod = new WebAssembly.Module(fs.readFileSync(path));
  assert.deepEqual(WebAssembly.Module.imports(mod), []);
  const e = new WebAssembly.Instance(mod, {}).exports;
  e.__wasm_call_ctors?.();
  for (const [lag, result] of [
    [-9501, -1], [-9500, 48000], [8579, 48000], [8580, 46201], [9500, 46201], [9501, -1],
  ]) {
    assert.equal(e.rail_tick(22400, 22400 - lag, 0, 8580), result);
  }
  const n = x.length, bytes = n * 4;
  let p;
  if (e.blood_alloc) {
    p = e.blood_alloc(2 * bytes, 16) >>> 0;
  } else {
    p = e.memory.buffer.byteLength;
    e.memory.grow(Math.ceil(bytes * 2 / 65536));
  }
  assert.ok(p > 0);
  new Int32Array(e.memory.buffer, p, n).set(x);
  const count = e.rail_run(p, n, p + bytes, n, 8580);
  assert.equal(count, expected.filter(y => y === -1).length);
  assert.deepEqual([...new Int32Array(e.memory.buffer, p + bytes, n)], expected);
  e.blood_free?.(p, bytes * 2);
  console.log(path, 'no imports, matched', n, 'outputs including resets,', count, 'requests');
}
