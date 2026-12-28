import type { CSSProperties, ReactNode } from "react";
import { AbsoluteFill, Img, interpolate, staticFile, useCurrentFrame } from "remotion";
import { font, glide, light, settle } from "./theme";
import { type SceneId, scenes, voiceDelay, FPS } from "./timing";

const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;

/** Moves 0 to 1 starting at `at`, over `frames`. The one timing helper every scene uses. */
export function useMove(at: number, frames = 24, easing = settle): number {
  return interpolate(useCurrentFrame(), [at, at + frames], [0, 1], { ...clamp, easing });
}

export const Background = ({ colors = light }: { colors?: typeof light }) => (
  <AbsoluteFill style={{ background: `radial-gradient(120% 90% at 50% 0%, ${colors.surface} 0%, ${colors.page} 55%, ${colors.fill} 100%)` }} />
);

/** Fades a whole scene in and out. */
export const Scene = ({ id, children }: { id: SceneId; children: ReactNode }) => {
  const frames = scenes.find((s) => s.id === id)!.frames;
  const frame = useCurrentFrame();
  const last = scenes.at(-1)!.id === id; // the video ends on its final frame
  const opacity = interpolate(frame, [0, 9, frames - 8, frames], [0, 1, 1, last ? 1 : 0], clamp);
  return <AbsoluteFill style={{ opacity, fontFamily: font, color: light.ink }}>{children}</AbsoluteFill>;
};

export const Headline = ({ children, color = light.ink }: { children: ReactNode; color?: string }) => {
  const move = useMove(3);
  return (
    <h1 style={{ position: "absolute", left: 120, right: 120, top: 66, margin: 0, textAlign: "center", fontSize: 88, lineHeight: 1.05, fontWeight: 650, letterSpacing: "-0.038em", color, opacity: move, translate: `0px ${(1 - move) * 22}px` }}>
      {children}
    </h1>
  );
};

export type Rect = { x: number; y: number; w: number; h: number };

/**
 * A rounded browser window showing part of a screenshot. `from` and `to` are areas of the app page in CSS
 * pixels (see public/shots/shots.json); only x, y and w count, as the height follows the window's shape.
 */
export const BrowserFrame = ({ src, from, to = from, at = 0, frames = 90, width, height, style, children }: {
  src: string; from: Rect; to?: Rect; at?: number; frames?: number; width: number; height: number; style?: CSSProperties; children?: (place: (r: Rect) => CSSProperties) => ReactNode;
}) => {
  const move = useMove(at, frames, glide);
  const BAR = 38;
  const mix = (a: number, b: number) => a + (b - a) * move;
  const scale = width / mix(from.w, to.w);
  const x = mix(from.x, to.x), y = mix(from.y, to.y);
  const place = (r: Rect): CSSProperties => ({ position: "absolute", left: (r.x - x) * scale, top: (r.y - y) * scale, width: r.w * scale, height: r.h * scale });
  return (
    <div style={{ position: "absolute", width, height, borderRadius: 26, overflow: "hidden", background: light.page, boxShadow: "0 0 0 1.5px rgb(0 0 0 / 9%), 0 40px 90px -36px rgb(0 0 0 / 38%)", ...style }}>
      <div style={{ height: BAR, background: light.fill, display: "flex", alignItems: "center", gap: 9, paddingLeft: 20 }}>
        {[0, 1, 2].map((i) => <i key={i} style={{ width: 11, height: 11, borderRadius: 9, background: "#c4c4bf" }} />)}
      </div>
      <div style={{ position: "relative", height: height - BAR, overflow: "hidden" }}>
        {/* Screenshots are taken at 2x, 1920 CSS pixels wide. */}
        <Img src={staticFile(`shots/${src}`)} style={{ position: "absolute", left: 0, top: 0, width: 1920, maxWidth: "none", transformOrigin: "0 0", transform: `translate(${-x * scale}px, ${-y * scale}px) scale(${scale})` }} />
        {children?.(place)}
      </div>
    </div>
  );
};

/** A dark outline drawn around something in a BrowserFrame. Give it place(rect) as style. */
export const Highlight = ({ at, style, pad = 8 }: { at: number; style: CSSProperties; pad?: number }) => {
  const move = useMove(at, 20);
  return (
    <div style={{ ...style, opacity: move }}>
      <div style={{ position: "absolute", inset: -pad, borderRadius: 18, border: `4px solid ${light.ink}`, scale: String(1.05 - 0.05 * move) }} />
    </div>
  );
};

/** Small honest note, such as "Days fast-forwarded for the demo". Sits just under the headline area. */
export const Note = ({ at = 0, children }: { at?: number; children: ReactNode }) => {
  const move = useMove(at, 18);
  return (
    <div style={{ position: "absolute", left: 0, right: 0, top: 172, display: "flex", justifyContent: "center", opacity: move }}>
      <span style={{ fontSize: 34, lineHeight: 1.2, color: light.ink, fontWeight: 550 }}>{children}</span>
    </div>
  );
};

/** Captions in a clear band at the bottom, a phrase at a time, with the current word darkest. */
export const Captions = ({ id, colors = light }: { id: SceneId; colors?: typeof light }) => {
  const now = (useCurrentFrame() - voiceDelay) / FPS;
  const { words } = scenes.find((s) => s.id === id)!;
  const phrases: (typeof words)[] = [[]];
  for (const w of words) {
    const line = phrases.at(-1)!;
    line.push(w);
    const long = line.map((x) => x.text).join(" ").length;
    if (/[.?!]$/.test(w.text) || (/,$/.test(w.text) && long > 14) || long > 44) phrases.push([]);
  }
  const full = phrases.filter((p) => p.length);
  // Do not strand one or two words on a line of their own.
  for (let i = full.length - 1; i > 0; i--) {
    if (full[i].length < 3 && !/[.?!]$/.test(full[i - 1].at(-1)!.text)) full[i - 1].push(...full.splice(i, 1)[0]);
  }
  const index = full.findLastIndex((p) => now >= p[0].start - 0.08);
  const phrase = full[Math.max(0, index)];
  if (now < words[0].start - 0.15 || now > words.at(-1)!.end + 0.45) return null;
  return (
    <div style={{ position: "absolute", left: 100, right: 100, bottom: 56, height: 96, display: "flex", alignItems: "center", justifyContent: "center" }}>
      <p style={{ margin: 0, fontFamily: font, fontSize: 50, lineHeight: 1.2, fontWeight: 600, letterSpacing: "-0.015em", textAlign: "center", color: colors.ink, whiteSpace: "nowrap" }}>
        {phrase.map((w, i) => <span key={i} style={{ opacity: now >= w.start - 0.05 ? 1 : 0.38 }}>{w.text}{i < phrase.length - 1 ? " " : ""}</span>)}
      </p>
    </div>
  );
};

/** The app's mark. */
export const Mark = ({ size = 120, color = light.ink, stroke = 1.5 }: { size?: number; color?: string; stroke?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth={stroke} strokeLinecap="round" strokeLinejoin="round">
    <path d="M5 4.5h9.5L19 9v10.5H5z" /><path d="m8.5 13.8 2.4 2.4 4.8-5" />
  </svg>
);
