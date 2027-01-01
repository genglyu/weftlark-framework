// Compare every ordered input and returned frame with a fresh, trusted build.
// No renderer, access to a live stream, or authorization follows from a match.
import { readFile } from "node:fs/promises";
import { deepStrictEqual, ok } from "node:assert/strict";

const [, , engine, path] = process.argv;
if (!engine || !path) throw new Error("node replay.mjs grove_crossing.wasm grove-crossing.json");
const {version, stream, events} = JSON.parse(await readFile(path, "utf8"));
ok(version === 1 && typeof stream === "string" && Array.isArray(events) && events.length);
const {instance} = await WebAssembly.instantiate(await readFile(engine), {});
const wasm = instance.exports;
const encode = new TextEncoder(), decode = new TextDecoder("utf-8", {fatal:true});
for (const [i, {input, frame}] of events.entries()) {
  ok(i === 0 ? input === null : input?.action, "missing action at frame "+i);
  const bytes = encode.encode(i === 0 ? stream : JSON.stringify(input));
  ok(bytes.length <= 8192, "input too long at frame "+i);
  for (const byte of bytes) wasm.append(byte);
  const ptr = wasm.dispatch();
  const reply = JSON.parse(decode.decode(new Uint8Array(wasm.memory.buffer, ptr, wasm.output_len())));
  ok(reply.scene && !reply.error, "invalid action at frame "+i);
  deepStrictEqual(reply, frame, "different result at frame "+i);
}
console.log("Grove Crossing: matched "+events.length+" frames");
