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
