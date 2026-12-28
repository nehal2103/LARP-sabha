import { interpolate } from "remotion";
import { BrowserFrame, Captions, Headline, Highlight, type Rect, Scene, useMove } from "../shared";
import { glide, stage } from "../theme";
import { cue } from "../timing";

const ID = "4-lessons";
const GAP = 1860; // one window plus the space between two
const window = { width: stage.width, height: stage.height };
const progress = { x: 414, y: 282, w: 1092, h: 125 };
const strip = { width: stage.width, height: 230 }; // only the progress line, so it stays large and clear
const stripStyle = { top: (stage.height - strip.height) / 2 };
const refsArea = { x: 698, y: 579, w: 795, h: 285 };
const refs = { x: 744, y: 706, w: 610, h: 123 };
const prose = { x: 716, y: 96, w: 760, h: 272 };
const quiz = { x: 646, y: 848, w: 900, h: 322 };
const tickArea = { x: 653, y: 1208, w: 560, h: 201 };
const tickClose = { x: 683, y: 1214, w: 500, h: 179 };
const tick = { x: 772, y: 1299, w: 322, h: 22 };

const mix = (a: Rect, b: Rect, t: number): Rect => ({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t, w: a.w + (b.w - a.w) * t, h: a.h + (b.h - a.h) * t });

export const Lessons = () => {
  const appear = useMove(4, 22);
  const step6 = useMove(cue(ID, "background") - 2, 8);
  const step12 = useMove(cue(ID, "background") + 13, 8);
  const step18 = useMove(cue(ID, "background") + 28, 8);
  const toRefs = useMove(cue(ID, "open") - 8, 24, glide);
  const toProse = useMove(cue(ID, "writes") - 6, 24, glide);
  const toQuiz = useMove(cue(ID, "builds") - 4, 24, glide);

  // Zoom to the tick while "checked against the paper" is said, then keep closing in very slowly.
  const zoomAt = cue(ID, "Every") + 4;
  const zoom = useMove(zoomAt, cue(ID, "paper") - zoomAt, glide);
  const closer = useMove(cue(ID, "paper"), cue(ID, "removed") - cue(ID, "paper"), glide);
  const view = mix(mix(quiz, tickArea, zoom), tickClose, closer);

  return (
    <Scene id={ID}>
      <Headline>Quizzes checked against the paper</Headline>
      <div style={{ position: "absolute", left: stage.left, top: stage.top, opacity: appear, translate: `${-GAP * (toRefs + toProse + toQuiz)}px ${interpolate(appear, [0, 1], [30, 0])}px` }}>
        <BrowserFrame src="progress-1.png" from={progress} {...strip} style={stripStyle} />
        <BrowserFrame src="progress-6.png" from={progress} {...strip} style={{ ...stripStyle, opacity: step6, boxShadow: "none" }} />
        <BrowserFrame src="progress-12.png" from={progress} {...strip} style={{ ...stripStyle, opacity: step12, boxShadow: "none" }} />
        <BrowserFrame src="progress-18.png" from={progress} {...strip} style={{ ...stripStyle, opacity: step18, boxShadow: "none" }} />
        <BrowserFrame src="lesson.png" from={refsArea} {...window} style={{ left: GAP }}>
          {(place) => <Highlight at={cue(ID, "references")} style={place(refs)} pad={14} />}
        </BrowserFrame>
        <BrowserFrame src="lesson.png" from={prose} {...window} style={{ left: GAP * 2 }} />
        <BrowserFrame src="lesson.png" from={view} {...window} style={{ left: GAP * 3 }}>
          {(place) => <Highlight at={cue(ID, "paper")} style={place(tick)} pad={18} />}
        </BrowserFrame>
      </div>
      <Captions id={ID} />
    </Scene>
  );
};
