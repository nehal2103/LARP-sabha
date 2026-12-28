import type { CSSProperties } from "react";
import { BrowserFrame, Captions, Headline, Highlight, Mark, Scene, useMove } from "../shared";
import { glide, light, stage } from "../theme";
import { cue } from "../timing";

const id = "2-solution";
const width = 940;
const left = (1920 - width) / 2;
// The form card, first its top half and then its bottom half (CSS pixels of the page).
const top = { x: 1011, y: 266, w: 501, h: 321 };
const bottom = { ...top, y: 469 };
const days = { x: 1053, y: 639, w: 201, h: 46 };
const button = { x: 1053, y: 703, w: 417, h: 44 };
const scale = width / top.w;
const drop = { x: left + (1261.5 - top.x) * scale, y: stage.top + 38 + (382 - top.y) * scale };

/** The paper being added: a small drawn PDF. */
const Pdf = () => (
  <svg width={210} height={272} viewBox="0 0 210 272" style={{ display: "block", overflow: "visible", filter: "drop-shadow(0 22px 26px rgb(0 0 0 / 22%))" }}>
    <path d="M18 0H150L210 60V254Q210 272 192 272H18Q0 272 0 254V18Q0 0 18 0Z" fill={light.surface} stroke="#b9b9b4" strokeWidth={2} />
    <path d="M150 0V46Q150 60 164 60H210Z" fill={light.strong} />
    <rect x={26} y={40} width={92} height={13} rx={6.5} fill={light.ink} />
    <rect x={26} y={62} width={66} height={13} rx={6.5} fill={light.ink} />
    {[158, 140, 158, 112].map((w, i) => <rect key={i} x={26} y={98 + i * 22} width={w} height={9} rx={4.5} fill="#cfcfca" />)}
    <rect x={26} y={200} width={88} height={46} rx={12} fill={light.ink} />
    <text x={70} y={233} textAnchor="middle" fontSize={28} fontWeight={700} fill={light.onInk}>PDF</text>
  </svg>
);

const Ring = ({ at, style }: { at: number; style: CSSProperties }) => {
  const move = useMove(at, 20);
  return <div style={{ ...style, opacity: move }}><div style={{ position: "absolute", inset: -10, borderRadius: 99, border: `4px solid ${light.ink}` }} /></div>;
};

export const Solution = () => {
  const open = cue(id, "give") - 20;
  const leave = useMove(open, 18, glide);
  const enter = useMove(open + 6, 30);
  const markIn = useMove(5, 26);
  const slide = useMove(cue(id, "paper", 2) - 14, 22, glide);
  const added = useMove(cue(id, "paper", 2) + 5, 9);
  const pan = cue(id, "deadline") + 9;
  const plan = useMove(cue(id, "agent"), 14);
  const shared = { from: top, to: bottom, at: pan, frames: 34, width, height: stage.height };
  return (
    <Scene id={id}>
      <Headline>Meet Paper Prep Tutor</Headline>
      <div style={{ position: "absolute", left: 960 - 170, top: 556 - 170, opacity: markIn * (1 - leave), scale: String(0.94 + 0.06 * markIn) }}><Mark size={340} stroke={1.3} /></div>
      <div style={{ position: "absolute", inset: 0, opacity: enter, translate: `0px ${(1 - enter) * 40}px` }}>
        <BrowserFrame src="form-empty.png" {...shared} style={{ left, top: stage.top }} />
        <BrowserFrame src="form-ready.png" {...shared} style={{ left, top: stage.top, opacity: added, boxShadow: "none" }}>
          {(place) => <>
            <div style={{ opacity: 1 - plan }}><Highlight at={pan + 30} style={place(days)} /></div>
            <Ring at={cue(id, "agent") + 6} style={place(button)} />
          </>}
        </BrowserFrame>
        <div style={{ position: "absolute", left: 1620 + (drop.x - 1620) * slide - 105, top: 520 + (drop.y - 520) * slide - 136, opacity: 1 - added, rotate: `${7 * (1 - slide)}deg`, scale: String(1 - 0.35 * slide) }}><Pdf /></div>
      </div>
      <Captions id={id} />
    </Scene>
  );
};
