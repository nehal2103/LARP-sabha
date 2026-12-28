import type { CSSProperties, ReactNode } from "react";
import { BrowserFrame, Captions, Headline, Highlight, Note, type Rect, Scene, useMove } from "../shared";
import { light, stage } from "../theme";
import { cue } from "../timing";

const id = "6-recovery";
const size = { width: stage.width, height: stage.height };

/**
 * The next picture inside the same window. The page clears, then the new one fades in, so two texts never
 * overlap; the window's own bar and shadow stay still. `same` skips the clearing when only a detail of the
 * page changed. Put it in a BrowserFrame's children.
 */
export const NextPage = ({ show, same = false, ...page }: {
  show: number; same?: boolean; src: string; from: Rect; to?: Rect; at?: number; frames?: number; children?: (place: (r: Rect) => CSSProperties) => ReactNode;
}) => (
  <>
    {!same && <div style={{ position: "absolute", inset: 0, background: light.page, opacity: useMove(show, 8) }} />}
    <BrowserFrame {...page} {...size} style={{ left: 0, top: -38, borderRadius: 0, boxShadow: "none", opacity: useMove(show + (same ? 0 : 5), 14) }} />
  </>
);

const progress = { x: 414, y: 74, w: 1092, h: 0 };
const message = { x: 768, y: 938, w: 388, h: 0 };

export const Recovery = () => {
  const stops = cue(id, "stops") - 10;
  const back = cue(id, "carries") - 4;
  const counts = cue(id, "counts") - 8;
  return (
    <Scene id={id}>
      <Headline>Interrupted? It carries on.</Headline>
      <BrowserFrame src="working.png" from={progress} {...size} style={{ left: stage.left, top: stage.top }}>
        {() => (
          <>
            <NextPage show={stops} same src="offline.png" from={progress} to={message} at={stops} frames={28} />
            <NextPage show={back} src="resumed.png" from={progress} />
            <NextPage show={counts} src="report.png" from={{ x: 410, y: 960, w: 1100, h: 0 }} to={{ x: 643, y: 1032, w: 510, h: 0 }} at={cue(id, "recovery")} frames={44}>
              {(place) => <Highlight at={cue(id, "finished")} pad={24} style={place({ x: 789, y: 1071, w: 226, h: 106 })} />}
            </NextPage>
          </>
        )}
      </BrowserFrame>
      <Note at={cue(id, "recovery")}>5 tasks: 1 server restart, 4 AI service errors</Note>
      <Captions id={id} />
    </Scene>
  );
};
