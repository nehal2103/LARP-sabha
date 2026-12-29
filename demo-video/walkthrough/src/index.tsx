import type { ReactNode } from "react";
import { AbsoluteFill, Composition, Img, interpolate, registerRoot, Sequence, staticFile, useCurrentFrame } from "remotion";
import { Background, Mark } from "../../src/shared";
import { font, light, settle } from "../../src/theme";
import edit from "./edit.json";

const FPS = 30;
const INTRO = 66, OUTRO = 84;
const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;
const WIN = { left: 130, top: 34, width: 1660, height: 934 }; // the app window, 16:9
type Frame = [picture: number, x: number, y: number, camX: number, camY: number, camW: number, press: number | null];
const frames = edit.frames as Frame[];
const steps = edit.steps as { from: number; text: string; note: string | null }[];

const Picture = ({ f, opacity = 1 }: { f: Frame; opacity?: number }) => {
  const scale = WIN.width / f[5];
  return <Img src={staticFile(`f/${f[0]}.jpg`)} style={{ position: "absolute", left: 0, top: 0, width: 1280, height: 720, maxWidth: "none", transformOrigin: "0 0", transform: `scale(${scale}) translate(${-f[3]}px, ${-f[4]}px)`, opacity }} />;
};

const App = () => {
  const n = Math.min(useCurrentFrame(), frames.length - 1);
  const f = frames[n];
  const scale = WIN.width / f[5];
  // Where one filmed stage meets the next, the old picture melts away instead of jumping.
  const cut = edit.cuts.findLast((c) => c <= n) ?? 0;
  const melt = cut > 0 ? interpolate(n - cut, [0, 10], [1, 0], clamp) : 0;
  const press = f[6];
  const squeeze = press === null ? 1 : interpolate(press, [0, 0.08, 0.3], [1, 0.84, 1], clamp);
  return (
    <div style={{ position: "absolute", ...WIN, borderRadius: 22, overflow: "hidden", background: light.page, boxShadow: "0 0 0 1.5px rgb(0 0 0 / 10%), 0 34px 80px -34px rgb(0 0 0 / 40%)" }}>
      <Picture f={f} />
      {melt > 0 ? <Picture f={frames[cut - 1]} opacity={melt} /> : null}
      <div style={{ position: "absolute", left: (f[1] - f[3]) * scale, top: (f[2] - f[4]) * scale }}>
        {press !== null ? <i style={{ position: "absolute", left: -34, top: -34, width: 68, height: 68, borderRadius: 99, background: "rgb(120 120 120 / 45%)", scale: String(interpolate(press, [0, 0.45], [0.25, 1], { ...clamp, easing: settle })), opacity: interpolate(press, [0.05, 0.5], [1, 0], clamp) }} /> : null}
        <svg width={40} height={44} viewBox="0 0 20 22" style={{ position: "absolute", left: -4, top: -3, scale: String(squeeze), transformOrigin: "4px 3px", filter: "drop-shadow(0 2px 3px rgb(0 0 0 / 35%))" }}>
          <path d="M2 1.500v15.600l4.200-3.700 2.700 6.200 2.700-1.200-2.700-6.100h5.700z" fill="#111" stroke="#fff" strokeWidth={1.400} strokeLinejoin="round" />
        </svg>
      </div>
    </div>
  );
};

const Steps = () => {
  const n = useCurrentFrame();
  const i = steps.findLastIndex((s) => s.from <= n);
  if (i < 0) return null;
  const { from, text, note } = steps[i];
  const show = interpolate(n, [from, from + 16], [0, 1], { ...clamp, easing: settle });
  return (
    <div style={{ position: "absolute", left: 0, right: 0, top: 990, display: "flex", alignItems: "baseline", justifyContent: "center", gap: 22, fontFamily: font, opacity: show, translate: `0px ${(1 - show) * 10}px` }}>
      <span style={{ fontSize: 42, fontWeight: 620, letterSpacing: "-0.02em", color: light.ink }}>{text}</span>
      {note ? <span style={{ fontSize: 28, fontWeight: 500, color: light.muted }}>{note}</span> : null}
    </div>
  );
};

const Card = ({ frames: length, children, last = false }: { frames: number; children: ReactNode; last?: boolean }) => {
  const n = useCurrentFrame();
  const show = interpolate(n, [last ? 0 : 0, 14], [0, 1], { ...clamp, easing: settle });
  const leave = last ? 1 : interpolate(n, [length - 12, length], [1, 0], clamp);
  return (
    <AbsoluteFill style={{ opacity: Math.min(show, leave), fontFamily: font, color: light.ink }}>
      <Background />
      <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", gap: 18, translate: `0px ${(1 - show) * 14}px` }}>{children}</AbsoluteFill>
    </AbsoluteFill>
  );
};
const Name = ({ line }: { line: string }) => (
  <>
    <Mark size={130} />
    <h1 style={{ margin: 0, fontSize: 132, lineHeight: 1.05, fontWeight: 650, letterSpacing: "-0.04em" }}>Paper Prep Tutor</h1>
    <p style={{ margin: 0, fontSize: 40, fontWeight: 500, color: light.muted }}>{line}</p>
  </>
);

const total = INTRO - 12 + frames.length + OUTRO - 14;
const Walkthrough = () => (
  <AbsoluteFill>
    <Background />
    <Sequence from={INTRO - 12} durationInFrames={frames.length + 14}><App /><Steps /></Sequence>
    <Sequence durationInFrames={INTRO}><Card frames={INTRO}><Name line="A walkthrough in the real app" /></Card></Sequence>
    <Sequence from={total - OUTRO} durationInFrames={OUTRO}>
      <Card frames={OUTRO} last><Name line="LearningPanda AI Agents Hackathon, PS09" /><p style={{ margin: 0, fontSize: 26, color: light.muted }}>Demo paper: Reflexion, Shinn et al., 2023, CC BY 4.0</p></Card>
    </Sequence>
  </AbsoluteFill>
);

registerRoot(() => <Composition id="Walkthrough" component={Walkthrough} durationInFrames={total} fps={FPS} width={1920} height={1080} />);
