# @marginofmath Learned Edit Rules

Standing log of user-directed visual, timing, pacing, and editorial fixes.
Whenever a timestamped fix or correction is requested, append a permanent rule below before concluding the task so future runs never repeat the issue.

## Rule Format
- **Date (IST):** `YYYY-MM-DD HH:MM`
- **Scope:** `Shorts` | `Weekly Landscape` | `Finley Rig` | `Audio/Captions` | `Global`
- **Trigger / Symptom:** What went wrong (including timestamp if applicable).
- **Permanent Rule:** Exact behavior or constraint to enforce going forward.
- **Files:** Affected config/code paths.

---

## Active Rules

### 2026-12-03 20:07 IST — Baseline Design System Lock
- **Scope:** `Global`
- **Trigger / Symptom:** Initial brand & motion standardization.
- **Permanent Rule:** Use dark editorial slate (`#141619`) with warm off-white (`#FAF7F0`) ink, snappy `cubic-bezier(0.22, 1, 0.36, 1)` transitions with zero static wobble, `Plus Jakarta Sans Bold` + tabular monospace math, and layered Finley rig parts (round bald head, round black glasses, white button-down shirt, `#2563EB` cobalt tie).
- **Files:** `config/brand_design_system.md`

### 2026-12-03 20:45 IST — Editorial Palette, Surface-Adaptive Contrast & Unified Outro Lock
- **Scope:** `Global`
- **Trigger / Symptom:** Brand & rendering refresh for Shorts and Long-Form.
- **Permanent Rule:** Use Deep Slate (`#16202A`), Warm Ivory (`#F4F1EA`), Soft Gold (`#E0A938`), Calm Teal (`#2A8C82`) with automatic surface contrast (`#F4F1EA`/`#E0A938` on dark; `#16202A`/`#B87D14`/`#1F6E66` on light parchment). Use geometric sans-serif (`Montserrat`/`Poppins`/`Lato` -> system fallback) with uppercase wide-tracked (`+4%`–`+6%`) headers and tabular-aligned figures. Style cards/receipts/captions as layered editorial plates (soft shadows, crisp borders, metric bars; no flat boxes or blue-underlined single words), keep `24–36 px` vertical gap between stacked pills, vary framing/props across beats, and render the outro in the unified Finley world without switching to an external illustrated face.
- **Files:** `config/brand_design_system.md`, `config/themes/money_psychology/theme.yaml`, `engine/renderer/design_tokens.py`, `engine/renderer/compositor.py`, `engine/agents/editor_agent.py`, `engine/weekly_episode.py`

### 2026-12-06 16:58 IST — Warm Editorial Ivory, Live Math Continuity, Beat Sync & Director Gate
- **Scope:** `Shorts`
- **Trigger / Symptom:** Standardization of Warm Editorial Ivory (`#FAF9F5`/`#F0EEE6`) full-bleed `1080x1920` framing, live-ticking simulation motion, rhythm sync, and automated QA loop-back.
- **Permanent Rule:** Render full-bleed `1080x1920` on `#FAF9F5` / `#F0EEE6` (`#1F1E1D` ink, `#D97757` terracotta, `#2A8C82` teal, `#E0A938` gold; `cobalt_ivory` comparison flag `#F7F5EB`/`#1D5CE6`). Keep comparison charts, live-ticking counters, coin stacks, and curves visible through the `payoff` beat; snap transitions and micro-SFX ticks onto detected audio rhythm beats; use stable 2–3 word lower-zone captions with `#E0A938` active word highlight; and enforce the Director Gate (`evaluate_director_gate`) checking runtime, safe-zone clearance above Finley's head, math consistency, WCAG palette contrast, and non-verbal ending rules with selective loop-back (max 2 retries per stage) while preserving 3 Shorts/day (`08:00`/`16:00`/`00:00` IST + jitter) and 2 weekly episodes (Wed/Sat `20:47` IST).
- **Files:** `engine/renderer/design_tokens.py`, `engine/renderer/shot_recipes.py`, `engine/renderer/manim_layer.py`, `engine/renderer/compositor.py`, `engine/renderer/audio_mixer.py`, `engine/agents/editor_agent.py`, `engine/agents/director_gate.py`, `engine/orchestrator.py`
