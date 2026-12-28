# Building a scene

Read `BRIEF.md`, `src/theme.ts`, `src/timing.ts`, `src/shared.tsx` and `public/shots/shots.json` first. Edit **only your own
files in `src/scenes/`**. Do not change shared files; if one needs a change, say so in your report.

Each file exports one component (`export const Hook = () => …`) that returns
`<Scene id="1-hook"><Headline>…</Headline> … <Captions id="1-hook" /></Scene>`. The background and voice are added in Root.

- Canvas 1920x1080. Headline: y 84 to 180. A `Note` sits at y 186. Visuals stay inside `stage` (x 120 to 1800, y 236 to 876).
  Captions own y 920 to 1030. Nothing else may enter that band.
- Use exactly the headline in BRIEF.md's scene table. Captions come from the voice; never retype narration.
- Time everything from `cue(id, "word")`, `voiceDelay` and `useMove`. Never hardcode when something is said.
- One main movement at a time, easing with `settle` or `glide`. No bounce, no flashy effects. CSS transitions do not render.
- App pictures go in `BrowserFrame`. Areas are CSS pixels of the page (screenshots are 1920 CSS px wide, saved at 2x). The
  window's visible area is `width` by `height - 38`; a crop of width `w` shows `w * (height - 38) / width` of page height.
- **Readable on a phone:** app text must end up at least 26px tall type on the 1920 canvas. App body text is 15 to 17 CSS px, so the crop must
  be at most about `width / 1.75` CSS px wide when text matters. Crop to what matters instead of showing a page.
- Only white, off-white, gray and black. Red, green, yellow only as small status icons.
- Never show: author emails, local paths, sample-mode text. Never fake app content or draw a fake screenshot.
- In scrolled full-page shots the app's top bar floats mid-page (`lesson` near y 390, `map-lit` near y 680 to 750). Keep it out of crops.

Check your work: `npx tsc --noEmit -p .` then
`npx remotion still src/index.ts Demo out/check-<scene>-<n>.png --frame=<absolute frame> --scale=0.5`
(absolute frame = scene `from` in `timing.ts` + local frame). Look at the start, middle and end of each scene, plus the middle of each move,
and fix what looks wrong. Delete your check images when finished.
