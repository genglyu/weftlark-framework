const assert = require('node:assert/strict');
const fs = require('node:fs');
const mod = new WebAssembly.Module(fs.readFileSync('runtime.wasm'));
assert.deepEqual(WebAssembly.Module.imports(mod), []);
const device = new WebAssembly.Instance(mod, {}).exports;
for (const cancel of [0, 1, 1, 0]) {
  assert.equal(device.probe(cancel), 1 - cancel);
}
console.log('WASM: no imports, 1 write then revoke, 0 writes if revoked first');
