import { interpolate } from "remotion";
import { BrowserFrame, Captions, Headline, Highlight, Scene, useMove } from "../shared";
import { glide, stage } from "../theme";
import { cue } from "../timing";

const ID = "3-plan";
const GAP = 1860; // one window plus the space between two
const window = { width: stage.width, height: stage.height };
const mapWide = { x: 500, y: 1357, w: 920, h: 330 };
const mapClose = { x: 520, y: 1364, w: 880, h: 315 };
const daysStart = { x: 411, y: 359, w: 826, h: 296 };
const daysEnd = { ...daysStart, x: 682 };
const deadline = { x: 1368, y: 385, w: 127, h: 264 };

export const Plan = () => {
  const lit = useMove(cue(ID, "which"), 22);
  const slide = useMove(cue(ID, "Then"), 30, glide);
  const appear = useMove(6, 24);
  const panAt = cue(ID, "each") + 4;
  const panEnd = cue(ID, "deadline") + 4;
  const camera = { from: mapWide, to: mapClose, at: 6, frames: cue(ID, "first", 2) - 6, ...window };
  return (
    <Scene id={ID}>
      <Headline>Learn things in the right order</Headline>
      <div style={{ position: "absolute", left: stage.left, top: stage.top, opacity: appear, translate: `${-GAP * slide}px ${interpolate(appear, [0, 1], [30, 0])}px` }}>
        <BrowserFrame src="map.png" {...camera} />
        <BrowserFrame src="map-lit.png" {...camera} style={{ opacity: lit, boxShadow: "none" }} />
        <BrowserFrame src="days.png" from={daysStart} to={daysEnd} at={panAt} frames={panEnd - panAt} {...window} style={{ left: GAP }}>
          {(place) => <Highlight at={panEnd} style={place(deadline)} pad={2} />}
        </BrowserFrame>
      </div>
      <Captions id={ID} />
    </Scene>
  );
};
