# Data & Memory Operational Rules

## YouTube Analytics Ingestion
- `engine/agents/analytics_ingestion.py` pulls recent Shorts and long-form video metrics plus per-video `elapsedVideoTimeRatio` retention curves using `yt-analytics.readonly` OAuth credentials (`YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN`).
- Always write both `data/analytics_insights.json` and `data/analytics_insights.md` atomically.
- If credentials are missing, lack `yt-analytics.readonly` scope, or return empty data, fall back safely without failing the render/publish pipeline.

## Persisted Recent-Scripts Log
- `memory/recent_scripts.json` records every processed Short and weekly episode right after rendering and QA pass (before upload), storing `topic_id`, `topic_idea`, `scenario`, `title`, `hook_line`, `key_numbers`, `opening_scene`, and `closing_line`.
- GitHub Actions workflows (`.github/workflows/daily_short.yml` and `.github/workflows/weekly_episode.yml`) must commit both `memory/` and `data/` on scheduled/main runs while preserving the 3 Shorts/day (08:00, 16:00, 00:00 IST) and 2 long-form/week (Wed & Sat 20:47 IST) schedules.

## Agent 1 Pre-Run Gate
- `engine/agents/topic_agent.py` (`pick_topic`) must read `data/analytics_insights.json` (or `.md` fallback) and `memory/recent_scripts.json` before selecting a topic/angle.
- Block duplicate scenarios, back-to-back identical key numbers (such as `$120` vs. `$132`), and back-to-back identical opening hooks.
- Pass retention insights to topic selection and script generation to sharpen opening hooks, mid-video pacing, and story-matched endings.

## Analytics Loop & Strategy Weights
- `analytics_loop.py` keeps `SHORTS_FEED` and long-form scoring strictly separated, prioritizing Shorts Stayed-to-Watch (`engagedViews / views` + early retention) and Subscriber Conversion (`subscribersGained` per 1,000 engaged views), while tracking long-form `averageViewDuration` and `pilot_8_9m` rollout readiness separately.
- Seeded priors and bounded updates live in `strategy_weights.json` (`[0.15, 0.45]`) and `config/learned_edit_rules.md`; `GEMINI.md` stays concise and static.
