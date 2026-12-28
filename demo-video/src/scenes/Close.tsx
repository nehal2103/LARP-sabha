import { AbsoluteFill, interpolateColors } from "remotion";
import { Background, BrowserFrame, Captions, Mark, Scene, useMove } from "../shared";
import { dark, glide, light, stage } from "../theme";
import { cue } from "../timing";

const id = "9-close";
// Today's hero, then the days ahead (CSS pixels of the page). The right edge falls between two days.
const hero = { x: 400, y: 112, w: 962, h: 345 };
const days = { ...hero, y: 370 };

export const Close = () => {
  const enter = useMove(3, 28);
  const night = useMove(cue(id, "from"), 38, glide);
  const end = useMove(cue(id, "to") - 6, 40, glide);
  const gone = useMove(cue(id, "to") - 15, 18, glide);
  const rest = useMove(cue(id, "talk") + 14, 28);
  const colors = Object.fromEntries((Object.keys(light) as (keyof typeof light)[]).map((k) => [k, interpolateColors(night, [0, 1], [light[k], dark[k]])])) as typeof light;
  const shot = { from: hero, to: days, at: cue(id, "tutor"), frames: 84, width: stage.width, height: stage.height };
  const line = { position: "absolute", left: 0, right: 0, textAlign: "center", color: colors.muted } as const;
  return (
    <Scene id={id}>
      <Background colors={colors} />
      <div style={{ position: "absolute", ...stage, opacity: enter * (1 - gone), translate: `0px ${(1 - enter) * 40}px`, scale: String(1 - 0.04 * gone) }}>
        <BrowserFrame src="returned.png" {...shot} style={{ opacity: Math.min(1, 2 * (1 - night)) }} />
        <BrowserFrame src="returned-dark.png" {...shot} style={{ opacity: night, boxShadow: "0 0 0 1.5px rgb(255 255 255 / 14%)" }} />
        {/* The shared window's title bar is always light, so tint it here as the scene darkens. */}
        <div style={{ position: "absolute", left: 0, top: 0, width: stage.width, height: 38, borderRadius: "26px 26px 0 0", background: colors.fill, display: "flex", alignItems: "center", gap: 9, paddingLeft: 20, boxSizing: "border-box" }}>
          {[0, 1, 2].map((i) => <i key={i} style={{ width: 11, height: 11, borderRadius: 9, background: interpolateColors(night, [0, 1], ["#c4c4bf", "#5a5a58"]) }} />)}
        </div>
      </div>
      <AbsoluteFill>
        <div style={{ position: "absolute", left: 960 - 85, top: 270, opacity: rest, translate: `0px ${(1 - rest) * 18}px` }}><Mark size={170} color={colors.ink} stroke={1.4} /></div>
        {/* The name starts as the headline and becomes the closing title. */}
        <h1 style={{ ...line, margin: 0, top: 460, height: 180, lineHeight: "180px", fontSize: 170, fontWeight: 650, letterSpacing: "-0.038em", color: colors.ink, opacity: enter, translate: `0px ${-420 * (1 - end) + (1 - enter) * 22}px`, scale: String(88 / 170 + (1 - 88 / 170) * end) }}>Paper Prep Tutor</h1>
        <p style={{ ...line, margin: 0, top: 686, fontSize: 46, fontWeight: 500, letterSpacing: "-0.015em", opacity: rest, translate: `0px ${(1 - rest) * 18}px` }}>LearningPanda AI Agents Hackathon, PS09</p>
        <p style={{ ...line, margin: 0, top: 832, fontSize: 28, opacity: rest }}>Demo paper: Reflexion, Shinn et al., 2023, CC BY 4.0</p>
      </AbsoluteFill>
      <Captions id={id} colors={colors} />
    </Scene>
  );
};
