import { BrowserFrame, Captions, Headline, Highlight, Note, Scene } from "../shared";
import { stage } from "../theme";
import { cue } from "../timing";
import { NextPage } from "./Recovery";

const id = "8-difference";

/** One topic, Large Language Models, followed through one window: passed, due, asked, faded, back in the plan. */
export const Difference = () => {
  const later = cue(id, "days") - 6;
  const asked = cue(id, "with");
  const faded = cue(id, "forgotten") - 8;
  const returned = cue(id, "to");
  return (
    <Scene id={id}>
      <Headline>It checks that you still remember</Headline>
      <Note at={later}>Days fast-forwarded for the demo</Note>
      <BrowserFrame src="passed.png" from={{ x: 646, y: 848, w: 900, h: 0 }} to={{ x: 716, y: 856, w: 760, h: 0 }} at={cue(id, "different")} frames={70} width={stage.width} height={stage.height} style={{ left: stage.left, top: stage.top }}>
        {() => (
          <>
            <NextPage show={later} src="check-due.png" from={{ x: 408, y: 752, w: 700, h: 0 }} />
            <NextPage show={asked} src="check.png" from={{ x: 692, y: 240, w: 808, h: 0 }} to={{ x: 692, y: 372, w: 808, h: 0 }} at={asked + 10} frames={50} />
            <NextPage show={faded} src="faded.png" from={{ x: 689, y: 110, w: 814, h: 0 }} />
            <NextPage show={returned} src="returned.png" from={{ x: 408, y: 1246, w: 760, h: 0 }} to={{ x: 414, y: 1214, w: 1092, h: 0 }} at={returned + 16} frames={36}>
              {(place) => <Highlight at={cue(id, "extra")} pad={-5} style={place({ x: 424, y: 1317, w: 1072, h: 79 })} />}
            </NextPage>
          </>
        )}
      </BrowserFrame>
      <Captions id={id} />
    </Scene>
  );
};
