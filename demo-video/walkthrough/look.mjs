// Stills from the walkthrough: node walkthrough/look.mjs <outDir> <frame> ...
import { bundle } from "@remotion/bundler"; import { openBrowser, renderStill, selectComposition } from "@remotion/renderer"; import path from "node:path";
const [out, ...frames] = process.argv.slice(2);
const serveUrl = await bundle({ entryPoint: path.resolve("walkthrough/src/index.tsx"), publicDir: path.resolve("walkthrough/public") });
const puppeteerInstance = await openBrowser("chrome"); const composition = await selectComposition({ serveUrl, id: "Walkthrough", puppeteerInstance });
console.log("seconds", composition.durationInFrames / 30);
const todo = frames.map((f) => Math.min(Number(f), composition.durationInFrames - 1));
await Promise.all([0, 1, 2].map(async () => { for (let f; (f = todo.shift()) !== undefined; ) await renderStill({ serveUrl, composition, puppeteerInstance, frame: f, scale: 0.5, output: `${out}/f${String(f).padStart(4, "0")}.png` }); }));
await puppeteerInstance.close({ silent: true });
