import timings from "../public/voice/timings.json";

export const FPS = 30;
export type SceneId = keyof typeof timings;
type Word = { text: string; start: number; end: number };

const LEAD = 0.5; // quiet before the voice starts, seconds
const TAIL = 1.1; // quiet after it ends
const EXTRA_END = 1.4; // the last scene stays a little longer

const ids = Object.keys(timings) as SceneId[];
let at = 0;
export const scenes = ids.map((id, i) => {
  const voice = timings[id];
  const seconds = LEAD + voice.duration + TAIL + (i === ids.length - 1 ? EXTRA_END : 0);
  const frames = Math.round(seconds * FPS);
  const scene = { id, from: at, frames, words: voice.words as Word[] };
  at += frames;
  return scene;
});
export const totalFrames = at;
export const voiceDelay = Math.round(LEAD * FPS);

/** Frame, within the scene, at which the voice starts saying a word. Matches ignoring punctuation. */
export function cue(id: SceneId, word: string, occurrence = 1): number {
  const plain = (t: string) => t.toLowerCase().replace(/[^\p{L}\p{N}']/gu, "");
  const hits = (timings[id].words as Word[]).filter((w) => plain(w.text) === plain(word));
  if (!hits[occurrence - 1]) throw new Error(`"${word}" (${occurrence}) is not said in ${id}`);
  return voiceDelay + Math.round(hits[occurrence - 1].start * FPS);
}
