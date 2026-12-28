import type { CSSProperties } from "react";
import { interpolate, useCurrentFrame } from "remotion";
import { BrowserFrame, Captions, Headline, Scene, useMove } from "../shared";
import { glide, light, stage } from "../theme";
import { cue } from "../timing";
import { NextPage } from "./Recovery";

const id = "7-approval";
const card = { x: 404, y: 768, w: 912, h: 0 };

/** A ring that closes in on the real button and dips, like a press. */
const Press = ({ at, style }: { at: number; style: CSSProperties }) => {
  const close = useMove(at - 14, 14);
  const dip = interpolate(useCurrentFrame(), [at, at + 5, at + 14], [0, 1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: glide });
  return (
    <div style={{ ...style, opacity: close }}>
      <div style={{ position: "absolute", inset: -(9 + 16 * (1 - close) - 6 * dip), borderRadius: 999, border: `4px solid ${light.ink}` }} />
      <div style={{ position: "absolute", inset: 0, borderRadius: 999, background: light.surface, opacity: 0.28 * dip }} />
    </div>
  );
};

export const Approval = () => {
  const saved = cue(id, "saved") - 6;
  return (
    <Scene id={id}>
      <Headline>It asks first</Headline>
      <BrowserFrame src="approval.png" from={{ x: 400, y: 755, w: 1040, h: 0 }} to={card} at={cue(id, "asks")} frames={56} width={stage.width} height={stage.height} style={{ left: stage.left, top: stage.top }}>
        {(place) => (
          <>
            <Press at={cue(id, "Approve") + 6} style={place({ x: 478, y: 1031, w: 151, h: 34 })} />
            <NextPage show={saved} src="approved.png" from={card} to={{ x: 408, y: 738, w: 640, h: 0 }} at={saved + 12} frames={44} />
          </>
        )}
      </BrowserFrame>
      <Captions id={id} />
    </Scene>
  );
};
