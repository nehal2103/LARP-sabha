// Renders many frames from one bundle: node capture/stills.mjs <outDir> <frame> <frame> ...
import { bundle } from "@remotion/bundler";
import { openBrowser, renderStill, selectComposition } from "@remotion/renderer";
import path from "node:path";
const [out, ...frames] = process.argv.slice(2);
const serveUrl = await bundle({ entryPoint: path.resolve("src/index.ts") });
const puppeteerInstance = await openBrowser("chrome");
const composition = await selectComposition({ serveUrl, id: "Demo", puppeteerInstance });
const todo = frames.map(Number);
await Promise.all([0, 1, 2].map(async () => { for (let f; (f = todo.shift()) !== undefined; ) await renderStill({ serveUrl, composition, puppeteerInstance, frame: f, scale: 0.5, output: `${out}/f${String(f).padStart(4, "0")}.png` }); }));
await puppeteerInstance.close({ silent: true });
