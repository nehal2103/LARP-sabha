# Demo video

The finished video is `out/demo.mp4`. What it says and why is in [BRIEF.md](BRIEF.md).

## Make it again after an edit

Run these from the `demo-video` folder:

    npm install          # first time only
    npm run studio       # preview in the browser while you edit
    npm run render       # writes out/demo.mp4, about 5 minutes

## Where to change things

| To change | Edit | Then |
|---|---|---|
| A headline or picture | `src/scenes/<Scene>.tsx` | `npm run render` |
| The words spoken | The Narration column in `BRIEF.md` | Run `voice/record.py`, then render |
| Colors and fonts | `src/theme.ts` | render |
| Music loudness | The `0.2` in `musicVolume`, in `src/Root.tsx` | render |
| The music itself | Replace `public/music.mp3` with music you are allowed to use, or delete it for none | render |

Scene lengths and captions follow the voice automatically. If you reword a scene, check the words its `cue(...)`
calls listen for in `src/scenes/`; the preview names any that are missing.

`voice/record.py` needs `pip install edge-tts mutagen` and sends the narration text to Microsoft's voice service.
`capture/film.py` retakes the app screenshots and needs `pip install playwright`, Microsoft Edge and the app copy.

The music is original, made by `music/compose.py`, so there is nobody to credit.

Demo paper: Reflexion, Shinn et al., 2023, [arXiv 2303.11366](https://arxiv.org/abs/2303.11366), CC BY 4.0.
