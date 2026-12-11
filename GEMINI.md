# Margin of Math (`@marginofmath`)

Automated educational video pipeline (Finley, 9:16 Shorts and 16:9 weekly episodes) built on Python, open-weight LLMs, Pillow, and FFmpeg.

## Entrypoints
- `main.py`: Short & long-form CLI (`--sample`, `--preview <mp4>`, `--longform`, `--platforms`, `--bundle-dir`, `--generate-only`, `--publish-only`).
- `engine/pipeline.py`: Unified generation + parallel decoupled YouTube & Instagram publishing CLI (`generate`, `publish`, `finalize`, `run`).
- `engine/weekly_episode.py`: Weekly 1080p episode pipeline (`--sample`, `--preview <mp4>`, `--tier`, or `--publish` for scheduled upload).
- `analytics_loop.py`: Guardrailed YouTube Analytics (`SHORTS_FEED` + long-form) self-tuning loop (`--dry-run` supported).
- `engine/agents/analytics_ingestion.py`: YouTube Analytics (`yt-analytics.readonly`) ingestion into `data/analytics_insights.json` and `data/analytics_insights.md`.

## Pipeline Architecture
- **LLM Router**: `engine/llm_client.py` + `engine/open_llm.py` (GitHub Models, OVHcloud, Groq, NVIDIA, OpenRouter, Mistral, SambaNova, Cloudflare, Z.ai, Gemma)
- **Agent 0 / Analyst**: `engine/agents/analytics_ingestion.py` + `engine/agents/analyst_agent.py`
- **Agent 1 / Topic**: `engine/agents/topic_agent.py` (`pick_topic`)
- **Agent 2 / Script**: `engine/agents/script_agent.py` (`write_script`)
- **Agent 3 / Critic**: `engine/agents/critic_agent.py` (`critique_script`)
- **Agent 4 / Director**: `engine/agents/director_agent.py` (`direct`)
- **Editor & QA**: `engine/agents/editor_agent.py`, `engine/agents/qa_agent.py`
- **Uploader**: `engine/agents/uploader_agent.py` (YouTube), `engine/agents/instagram_uploader.py` (Instagram Reels via Meta Graph API)

## State & Config
- `config/active_theme.yaml`, `config/models.yaml`, `config/themes/money_psychology/`
- `analytics_state.json`, `strategy_weights.json`, `config/learned_edit_rules.md`
- `memory/`: `history.json`, `instagram.json`, `learnings.json`, `longform.json`, `recent_scripts.json`
- `data/`: `analytics_insights.json`, `analytics_insights.md`
- Scoped operational rules live in `.agents/rules/`.
