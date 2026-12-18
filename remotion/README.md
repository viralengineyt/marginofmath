# Remotion Shorts renderer

Renders the picture for each Short from the script and the timed narration. Python still writes the script,
fact-checks it, makes the voice, builds the timeline and runs the QA gate; `engine/renderer/remotion_bridge.py`
writes `public/run/props.json`, runs `npx remotion render`, then masters the audio and muxes the final MP4.

Turn it off with the repository variable `SHORTS_RENDERER=python` (or the `renderer` input on a manual run).
If Remotion fails for any reason, the Python renderer takes over for that Short.

## Run it locally

    cd remotion && npm ci
    SHORTS_RENDERER=remotion python main.py        # renders the sample script

## Open-source pieces and their licenses

| Piece | License | Used for |
| --- | --- | --- |
| [Remotion](https://github.com/remotion-dev/remotion) | Remotion License (free for teams of up to 3, commercial use included) | the renderer |
| [Video ShotCraft](https://github.com/Vincentwei1021/video-shotcraft) | Apache-2.0 | `DigitRoll` (adapted), the karaoke caption fill, its motion rules (holds of 1 s or more, eased motion, few full-frame hits, large captions, deterministic frames) |
| [Manim](https://github.com/ManimCommunity/manim) | MIT | the equations clip in the revelation beat (transparent WebM) |
| [librosa](https://github.com/librosa/librosa) | ISC | speech onsets; chart cues snap to them (`snapToRhythm`) |
| [pixelfx](https://github.com/patch-gg/pixelfx) | MIT | vendored in `src/vendor/pixelfx`: sparkle bursts on the cheaper row and the Margin Rule stamp |
| [Lemo Opuscar](https://github.com/lemomo-ai/lemo-opuscar) | code MIT | the "marker on paper" look, rebuilt in our own code; its `mux.sh` two-pass loudness approach, ported to Python |
| [Rapier](https://github.com/dimforge/rapier) via [React Three Rapier](https://github.com/pmndrs/react-three-rapier) | Apache-2.0 / MIT | coin piles in the choice cards. React Three Rapier steps physics in real time, which breaks Remotion's out-of-order rendering, so the same Rapier engine is run ahead of time in `calculateMetadata` and played back frame by frame |
| [Kalam](https://fonts.google.com/specimen/Kalam), [Fredoka](https://fonts.google.com/specimen/Fredoka) | SIL OFL 1.1 | fonts, bundled in `public/fonts` |

Blender MCP is not part of the per-Short pipeline: it drives a running Blender app over an MCP connection,
which a GitHub runner does not have. It can still be used once to make 3D assets that are committed here.
