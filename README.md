# @marginofmath Automated Shorts Pipeline

The active theme defines the topic catalog, script and critic prompts, visual safe area, pacing targets, and publishing settings. The engine synthesizes narration, draws Finley's rig and captions, checks the rendered video, and uploads approved Shorts.

## Quick start

1. Install Python dependencies from `requirements.txt` and make `ffmpeg` and `ffprobe` available on PATH.
2. Set `GEMINI_API_KEY`, `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, and `YOUTUBE_REFRESH_TOKEN` in the local environment or GitHub Actions secrets.
3. Run `python main.py --preview tmp/margin-of-math-preview.mp4` locally or leave **Render a downloadable preview** selected when running **Daily Automated Short** in GitHub Actions. The manual preview requires only `GEMINI_API_KEY` and appears under **Artifacts** on the run page.
4. The schedule on `main` runs at 01:17, 11:49, and 18:23 UTC (06:47, 17:19, and 23:53 IST) and uploads approved Shorts with public visibility as soon as rendering finishes. The 23:53 IST slot only produces a Short while a retention trial slot remains. After the sixth confirmed trial upload, the two daily starts are 06:47 and 17:19 IST. To delay release by 2–60 minutes after rendering, enable `schedule_publication` in the theme. To run an upload manually, clear the preview option and select `main`.

Upload history records the opening line and scenario for later comparison. The pipeline does not import Shorts Feed retention metrics.

## Finley animation

The live renderer draws the rig for every frame. Use the theme's mascot motion settings to adjust pose transition speed and the pointing loop period. Dry narration amplitude drives mouth opening. Word boundaries drive the progressive captions.

Run `python -m engine.renderer.generate_mascot_sprites` to export the live rig's still poses into `tmp/finley-sprites` for comparison.

## Subscribe outro

The theme's optional `outro` section points to the approved video and sets the subscribe line and crossfade length. The line uses the narration voice and starts with the crossfade, after the payoff. The final card holds long enough for the line to finish.

## Retention experiments

`memory/learnings.json` holds the Studio baseline and the next planned variants. The writer and critic apply the first unused variant. A successful upload logs the trial and slot in `memory/history.json`. Preview runs render the same next slot without consuming it. After the last slot, normal topic selection resumes.

Compare variants at the same age after public release using a per-content export with video IDs. Update the recorded evidence when a new Studio export is available.
