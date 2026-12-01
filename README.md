# @marginofmath Automated Shorts Pipeline

Decoupled **Theme vs. Engine** pipeline running on GitHub Actions (`timeout-minutes: 10`), rendering **Finley** (`#FAF7F0` cream paper, round glasses, cobalt-blue tie `#2563EB`) with smooth Bézier poses, storm rain + white lightning consequence visuals, randomized background score gain, and `publishAt` scheduling jitter (`+2` to `+180` minutes).

## Quick Start
1. Ensure GitHub Secrets (`GEMINI_API_KEY`, `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN`) are set.
2. Run `python engine/renderer/generate_mascot_sprites.py` to generate Finley's sprite frames in `config/themes/money_psychology/assets/mascot/`.
3. Add a `.ttf` font in `config/themes/money_psychology/assets/fonts/` (or rely on system DejaVu fonts) and optional `.wav`/`.mp3` files under `assets/bgm/` and `assets/sfx/`.
4. Test locally or trigger **Daily Automated Short** via `workflow_dispatch` in GitHub Actions.
