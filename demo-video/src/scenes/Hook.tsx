import { Captions, Headline, Scene, useMove } from "../shared";
import { glide, light, stage } from "../theme";
import { cue } from "../timing";

const id = "1-hook";
const GROUND = 604;
const mix = (a: number, b: number, t: number) => a + (b - a) * t;

/** A tall block for one day, styled like the app's plan. The last one is the day of the talk. */
const Day = ({ n, focus, end }: { n: number; focus: number; end: number }) => {
  const move = useMove(cue(id, "seven") + n * 5, 26);
  const flag = useMove(cue(id, "remember"), 34);
  const last = n === 6;
  const x = 724 + n * 137, w = 122, top = 196;
  const opacity = move * mix(mix(1, 0.3, focus), last ? 1 : 0.38, end);
  return (
    <g opacity={opacity} transform={`translate(0 ${(1 - move) * 36})`}>
      <text x={x + w / 2} y={top - 22} textAnchor="middle" fontSize={27} fontWeight={600} letterSpacing="-0.01em" fill={n === 0 || last ? light.ink : light.muted}>
        {n === 0 ? "Today" : last ? "Your talk" : `Day ${n + 1}`}
      </text>
      <rect x={x} y={top} width={w} height={GROUND - top} rx={22} fill={n === 0 ? light.ink : last ? light.surface : light.strong} />
      {last && <>
        <rect x={x + 2} y={top + 2} width={w - 4} height={GROUND - top - 4} rx={20} fill="none" stroke={light.muted} strokeWidth={3} strokeDasharray="9 8" opacity={1 - end} />
        <rect x={x + 2} y={top + 2} width={w - 4} height={GROUND - top - 4} rx={20} fill="none" stroke={light.ink} strokeWidth={5} opacity={end} />
        <g opacity={flag} transform={`translate(${x + w / 2 - 24} ${mix(450, 424, flag)})`} strokeLinejoin="round" strokeLinecap="round">
          <path d="M0 0V-96" stroke={light.ink} strokeWidth={6} />
          <path d={`M0 -96H${56 * flag}L${42 * flag} -76L${56 * flag} -56H0Z`} fill={light.ink} stroke={light.ink} strokeWidth={5} />
        </g>
      </>}
    </g>
  );
};

/** Something the reader has not learned yet: a line of the paper opens up into a question. */
const Gap = ({ x, y, w, at }: { x: number; y: number; w: number; at: number }) => {
  const move = useMove(at, 24);
  return (
    <g opacity={move}>
      <rect x={x - 8} y={y - 27} width={w + 16} height={54} fill={light.surface} />
      <rect x={x} y={y - 23} width={w} height={46} rx={13} fill={light.page} stroke={light.ink} strokeWidth={3} strokeDasharray="7 7" />
      <text x={x + w / 2} y={y + 12} textAnchor="middle" fontSize={34} fontWeight={700} fill={light.ink}>?</text>
    </g>
  );
};

const Sheet = () => {
  const lines = [330, 290, 330, 310, 330, 200, 330, 300, 330, 316, 240];
  const line = (i: number) => 182 + i * 35;
  return (
    <g>
      <rect x={12} y={12} width={394} height={564} rx={22} fill={light.strong} />
      <rect width={394} height={564} rx={22} fill={light.surface} stroke="rgb(0 0 0 / 14%)" strokeWidth={2} />
      <rect x={32} y={42} width={270} height={22} rx={11} fill={light.ink} />
      <rect x={32} y={78} width={184} height={22} rx={11} fill={light.ink} />
      <rect x={32} y={122} width={120} height={11} rx={6} fill="#b9b9b4" />
      {lines.map((w, i) => <rect key={i} x={32} y={line(i) - 6} width={w} height={12} rx={6} fill="#cfcfca" />)}
      <Gap x={196} y={line(1)} w={118} at={cue(id, "assumes")} />
      <Gap x={62} y={line(4)} w={136} at={cue(id, "something")} />
      <Gap x={226} y={line(6)} w={104} at={cue(id, "haven't")} />
      <Gap x={106} y={line(9)} w={128} at={cue(id, "learned")} />
    </g>
  );
};

/** A plain standing reader. The head follows whatever the scene is about. */
const Reader = ({ wonder, end }: { wonder: number; end: number }) => {
  const elbow = [mix(176, 194, wonder), mix(318, 296, wonder)];
  const hand = [mix(222, 158, wonder), mix(346, 184, wonder)];
  return (
    <g strokeLinecap="round" strokeLinejoin="round" fill="none">
      <ellipse cx={122} cy={GROUND + 2} rx={112} ry={9} fill="rgb(0 0 0 / 8%)" />
      <path d="M100 392L92 584M144 392L152 584" stroke={light.muted} strokeWidth={46} />
      <path d="M78 594H112M140 594H178" stroke={light.ink} strokeWidth={22} />
      <path d="M62 236L46 322L62 396" stroke="#2c2c2c" strokeWidth={34} />
      <circle cx={63} cy={410} r={18} fill={light.strong} />
      <path d="M106 160V206" stroke="#c9c9c4" strokeWidth={32} transform="translate(16 0)" />
      <path d="M122 196C158 196 184 212 184 250V398Q184 416 166 416H78Q60 416 60 398V250C60 212 86 196 122 196Z" fill={light.ink} />
      <g transform={`rotate(${mix(5, -3, wonder) + end * 5} 122 168)`}>
        <circle cx={124} cy={116} r={56} fill={light.strong} />
        <path d="M172 88C160 48 124 44 98 54C62 66 54 104 66 142C72 154 82 160 88 160C82 132 92 112 112 102C134 96 156 98 172 88Z" fill={light.ink} />
      </g>
      <path d={`M166 236L${elbow[0]} ${elbow[1]}L${hand[0]} ${hand[1]}`} stroke={light.page} strokeWidth={42} />
      <path d={`M166 236L${elbow[0]} ${elbow[1]}L${hand[0]} ${hand[1]}`} stroke="#2c2c2c" strokeWidth={34} />
      <circle cx={hand[0]} cy={hand[1]} r={19} fill={light.strong} stroke={light.page} strokeWidth={3} />
    </g>
  );
};

export const Hook = () => {
  const enter = useMove(6, 30);
  const focus = useMove(cue(id, "open"), 32, glide);
  const wonder = useMove(cue(id, "where"), 30, glide);
  const end = useMove(cue(id, "still"), 32, glide);
  const size = mix(0.9, 1, focus);
  return (
    <Scene id={id}>
      <Headline>Seven days. One hard paper.</Headline>
      <svg viewBox={`0 0 ${stage.width} ${stage.height}`} style={{ position: "absolute", ...stage, overflow: "visible" }}>
        <g opacity={enter} transform={`translate(0 ${(1 - enter) * 24})`}>
          <g opacity={mix(1, 0.38, end)} transform={`translate(457 ${GROUND}) scale(${size}) translate(-197 -564)`}><Sheet /></g>
          <Reader wonder={wonder} end={end} />
        </g>
        {Array.from({ length: 7 }, (_, n) => <Day key={n} n={n} focus={focus} end={end} />)}
      </svg>
      <Captions id={id} />
    </Scene>
  );
};
