import { interpolate } from "remotion";
import { BrowserFrame, Captions, Headline, Highlight, Scene, useMove } from "../shared";
import { stage } from "../theme";
import { cue } from "../timing";

const ID = "5-research";
const run = { x: 434, y: 899, w: 780, h: 279 };
const paper = { ...run, y: 1435 };
const onSchedule = { x: 475, y: 940, w: 155, h: 14 }; // "Finished, ran on schedule"

export const Research = () => {
  const appear = useMove(4, 22);
  const scrollAt = cue(ID, "and") - 8;
  return (
    <Scene id={ID}>
      <Headline>New papers, on schedule</Headline>
      <div style={{ position: "absolute", left: stage.left, top: stage.top, opacity: appear, translate: `0px ${interpolate(appear, [0, 1], [30, 0])}px` }}>
        <BrowserFrame src="research.png" from={run} to={paper} at={scrollAt} frames={cue(ID, "OpenAlex") + 20 - scrollAt} width={stage.width} height={stage.height}>
          {(place) => <Highlight at={cue(ID, "schedule") - 6} style={place(onSchedule)} />}
        </BrowserFrame>
      </div>
      <Captions id={ID} />
    </Scene>
  );
};
