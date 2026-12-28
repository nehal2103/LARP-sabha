import { Audio } from "@remotion/media";
import type { FC } from "react";
import { AbsoluteFill, Composition, getStaticFiles, interpolate, Sequence, staticFile } from "remotion";
import { Background } from "./shared";
import { FPS, scenes, type SceneId, totalFrames, voiceDelay } from "./timing";
import { Hook } from "./scenes/Hook";
import { Solution } from "./scenes/Solution";
import { Plan } from "./scenes/Plan";
import { Lessons } from "./scenes/Lessons";
import { Research } from "./scenes/Research";
import { Recovery } from "./scenes/Recovery";
import { Approval } from "./scenes/Approval";
import { Difference } from "./scenes/Difference";
import { Close } from "./scenes/Close";

const views: Record<SceneId, FC> = {
  "1-hook": Hook, "2-solution": Solution, "3-plan": Plan, "4-lessons": Lessons, "5-research": Research,
  "6-recovery": Recovery, "7-approval": Approval, "8-difference": Difference, "9-close": Close,
};

/** Quiet under the voice, easing in at the start and out with the last frame. */
const musicVolume = (frame: number) =>
  0.2 * interpolate(frame, [0, 45, totalFrames - 75, totalFrames - 1], [0, 1, 1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });

const Demo = () => {
  const music = getStaticFiles().find((f) => f.name === "music.mp3");
  return (
    <AbsoluteFill>
      <Background />
      {scenes.map(({ id, from, frames }) => {
        const View = views[id];
        return (
          <Sequence key={id} name={id} from={from} durationInFrames={frames}>
            <View />
            <Sequence from={voiceDelay} name="voice" layout="none"><Audio src={staticFile(`voice/${id}.mp3`)} /></Sequence>
          </Sequence>
        );
      })}
      {music ? <Audio src={music.src} volume={musicVolume} loop loopVolumeCurveBehavior="extend" /> : null}
    </AbsoluteFill>
  );
};

export const Root = () => <Composition id="Demo" component={Demo} durationInFrames={totalFrames} fps={FPS} width={1920} height={1080} />;
