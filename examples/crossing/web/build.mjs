// Produce one portable HTML file. No live server, CDN or device interface.
import { build } from "esbuild";
import { readFile, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const dir = fileURLToPath(new URL(".", import.meta.url));
const [, , wasm, dest] = process.argv;
if (!wasm || !dest) throw new Error("node build.mjs grove_crossing.wasm crossing.html");
const get = name => readFile(dir + name, "utf8");
const [out, data, html, css, license] = await Promise.all([
  build({entryPoints: [dir+"app.js"], bundle:true, write:false, minify:true,
         target: "es2020", format:"iife", legalComments:"inline"}),
  readFile(wasm), get("index.html"), get("styles.css"), get("node_modules/three/LICENSE")
]);
if (WebAssembly.Module.imports(new WebAssembly.Module(data)).length) throw new Error("host imports");
await writeFile(dest, html.replace("/*STYLE*/", () => css)
  .replace("<!--THREE-->", () => "<!--\n"+license+"\n-->")
  .replace("/*WASM*/", () => data.toString("base64"))
  .replace("/*JS*/", () => out.outputFiles[0].text.replace(/<\/script/gi,"<\\/script")));
