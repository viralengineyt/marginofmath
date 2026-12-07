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

### 2026-12-06 17:24 IST — Ban Generic Meta-Labels & Fake Verification/Progress-Ring Widgets
- **Scope:** `Shorts`
- **Trigger / Symptom:** Generic `"THE MATH"` / `"THE CATCH"` pill labels and circular percentage-ring / `"VERIFIED"` stamp widgets cluttering Warm Editorial Ivory frames.
- **Permanent Rule:** Never emit or render `"THE MATH"`, `"THE CATCH"`, circular percentage-ring widgets, or `"VERIFIED"` stamp badges anywhere in scripts, beats, headers, pills, charts, or captions. Use concrete story-specific labels or direct calculations/numbers while preserving `1080x1920` full-bleed Warm Editorial Ivory (`#FAF9F5` / `#F0EEE6`) contrast, Finley's rig, and the `3 Shorts/day` (`08:00`, `16:00`, `00:00` IST + jitter) and `2 long-form/week` (Wed & Sat `20:47` IST) schedule.
- **Files:** `engine/agents/script_agent.py`, `engine/agents/script_packaging_rules.py`, `engine/agents/critic_agent.py`, `engine/agents/director_gate.py`, `engine/agents/editor_agent.py`, `engine/renderer/compositor.py`, `engine/renderer/shot_recipes.py`, `config/themes/money_psychology/script_prompt.md`, `config/themes/money_psychology/critic_prompt.md`

### 2026-12-06 17:34 IST — No Stacked Header Sub-Pills & No Script-Stage Timeline Bar
- **Scope:** `Shorts`
- **Trigger / Symptom:** Secondary sub-pills stacked directly under the top header card (e.g. duplicate `"CHECK THE UNIT TAG"` or sub-pills under `"@MARGINOFMATH"`) and internal script-stage `"HOOK -> TRAP -> MATH -> PAYOFF"` timeline bar rendered on screen.
- **Permanent Rule:** Render only the single primary top header card without stacked sub-pills underneath. Never render internal script-stage labels (`HOOK`, `TRAP`, `MATH`, `PAYOFF`) on a timeline bar; render a timeline bar only when real story time/age milestones (e.g., `Age 25 -> 35 -> 45 -> 65`) are explicitly supplied, while keeping `1080x1920` full-bleed Warm Editorial Ivory (`#FAF9F5`/`#F0EEE6`) framing, Finley's rig, 2–3 word highlighted captions, and the 3 Shorts/day + 2 weekly episodes schedule intact.
- **Files:** `engine/renderer/compositor.py`, `engine/agents/editor_agent.py`, `engine/agents/director_gate.py`

### 2026-12-06 17:58 IST — Option A Pure Editorial Magazine & Zero Meta-Stamp Enforcement
- **Scope:** `Shorts`
- **Trigger / Symptom:** Residual `"LEDGER"` stamps (`shot_recipes.py` `card-stack` prop and `_draw_office_scene`), heavy explainer background graph grids, heavy top banner pills around headlines/`@MARGINOFMATH`, and center-placed Finley competing with card columns.
- **Permanent Rule:** Enforce Option A (Pure Editorial Magazine on `#FAF9F5` Warm Editorial Ivory with `#F0EEE6` soft cards, subtle paper shadows, `1px` hairline dividers, `#1F1E1D` ink, `#D97757` terracotta, `#2A8C82` teal, `#E0A938` gold, editorial serif 3–6 word headlines, tabular lining figures, and subtle understated `@MARGINOFMATH`). Never render `"LEDGER"`, `"VERIFIED"`, `"THE MATH"`, `"THE CATCH"`, `"HOOK -> TRAP -> MATH -> PAYOFF"`, circular progress rings, heavy graph grids, or stacked sub-pills. Keep Finley grounded in the lower-left safe zone with zero text over his head and zero card/label overlap, 2–3 word `#E0A938` highlighted captions, and preserve the `3 Shorts/day` (`08:00`, `16:00`, `00:00` IST + jitter) and `2 long-form/week` (Wed & Sat `20:47` IST) schedule.
- **Files:** `config/brand_design_system.md`, `config/learned_edit_rules.md`, `engine/renderer/design_tokens.py`, `engine/renderer/shot_recipes.py`, `engine/renderer/compositor.py`, `engine/renderer/audio_mixer.py`, `engine/agents/script_packaging_rules.py`, `engine/agents/director_gate.py`, `engine/agents/editor_agent.py`

### 2026-12-06 18:10 IST — Finley Left-During-Explanation, Smooth Eased Glide to Center on Outro
- **Scope:** `Shorts`
- **Trigger / Symptom:** Keeping Finley pinned to the left during the outro or snapping coordinates instantaneously between beats/outro.
- **Permanent Rule:** Keep Finley grounded on the left (`x <= 400`) during explanation/comparison beats so cards and numbers have clear space, and position Finley at horizontal center on the `outro` beat. Interpolate `x`, `y`, and scale smoothly with `ease_in_out_cosine` over `0.40s–0.60s` (beat-synced when rhythm beats are available) and fade out outgoing cards cleanly—never teleporting instantaneously—while preserving `1080x1920` Warm Editorial Ivory (`#FAF9F5`/`#F0EEE6`) framing, zero meta-stamps, 2–3 word `#E0A938` highlighted captions, non-verbal/single-takeaway endings, and the `3 Shorts/day` (`08:00`, `16:00`, `00:00` IST + jitter) + `2 long-form/week` (Wed & Sat `20:47` IST) schedule.
- **Files:** `engine/renderer/compositor.py`, `engine/agents/editor_agent.py`, `engine/agents/director_gate.py`, `config/brand_design_system.md`, `config/learned_edit_rules.md`

### 2026-12-06 18:18 IST — Finley 6-Pose Reference Sheet Lock
- **Scope:** `Finley Rig`
- **Trigger / Symptom:** Standardizing Finley's character styling and 6 core poses (`neutral`, `thinking`, `explaining`, `stressed`, `confident`, `pointing_a`/`pointing_b`) to match the canonical reference sheet.
- **Permanent Rule:** Render Finley with a clean round white head, bold `#1F1E1D` ink outline, white collared shirt, `#1D5CE6` cobalt-blue tie, and dark limbs/shoes, with zero decorative sheet labels or text over Finley's head. Implement distinct pose states: `neutral` (hands clasped in front, calm smile, round glasses), `thinking` (3/4 angled pose, hand near chin), `explaining` (both hands open outward, expressive mouth), `stressed` (both hands cupping sides of head, worried brows/frown + sweat drop), `confident` (left hand on hip, right hand pointing upward without prop override, signature half-lidded confident glasses & narrowed-brow self-assured expression), and `pointing_a` / `pointing_b` (`pointing_loop` alternating A <-> B) while preserving left-during-explanation / smooth eased center-on-outro motion, Option A Warm Editorial Ivory (`#FAF9F5`/`#F0EEE6`), and the `3 Shorts/day` + `2 long-form/week` cadence.
- **Files:** `engine/renderer/finley_rig.py`, `engine/renderer/compositor.py`, `config/themes/money_psychology/theme.yaml`, `config/learned_edit_rules.md`

### 2026-12-06 18:42 IST — Canonical Character-Sheet Proportions, Always-On Round Glasses & Flicker-Free Chart Continuity
- **Scope:** `Finley Rig`
- **Trigger / Symptom:** Previous rig had overly tall legs, floating neck gap, fork-like hands, sleepy confident eyelids, inverted brow asymmetry, hidden stressed hands / prop tag override during stressed escalation, and pose-blend opacity flicker on carried charts.
- **Permanent Rule:** Match the canonical reference sheet's `1 : 0.92 : 1.08` (`head : torso : legs`) proportions (`WIDTH=480, HEIGHT=760`), seat the round head directly on the crisp white shirt collar with zero floating stick-neck gap, use `#3B3E44` limbs with `#1F1E1D` outline and outward-pointing rounded shoes, and ALWAYS render intact, unclipped round glasses (bridge, circular frames, and side temples) across every pose (`neutral`, `thinking` 3/4 profile nose, `explaining` open palms + swinging tie, `stressed` foreground head-cupping hands + sweat drop + worried brows, `confident` raised left brow / lowered right brow + upper-lid confident glasses + upward point + hip hand, and `pointing_a` / `pointing_b` with cross-body left-pointing hand). Never render sheet labels/annotations (`FINLEY`, `ROUND GLASSES`, `COBALT-BLUE TIE`, `TRAP`, `SMART`, `REPEAT`, compass/audience text) into frames, never override `stressed`/`thinking`/`confident`/`pointing_*` hands with wrist props, and decouple comparison-card fade-in from `pose_blend` via `effective_chart_t`.
- **Files:** `engine/renderer/finley_rig.py`, `engine/renderer/compositor.py`, `config/learned_edit_rules.md`

### 2026-12-06 18:59 IST — Hook-Center to Left-Explanation to Outro-Center Choreography, Active Pose Cycling & Syllable Mouth Motion
- **Scope:** `Shorts`
- **Trigger / Symptom:** Finley started on the left during the opening hook, mouth levels saturated flat at `1.0` or froze on outro, revelation beats stayed on a single pose, and `thinking` profile nose looked overly sharp.
- **Permanent Rule:** Start Finley horizontally centered on the opening `hook` beat beneath side-by-side Option A/B cards (`stage_card_bounds(..., is_hook=True)`), smoothly glide via `ease_in_out_cosine` over `0.40s–0.60s` (beat-aligned) to the left lane for explanation/comparison/payoff beats (`x <= 275`), and smoothly glide back to horizontal center on `outro`. Cycle poses actively across micro-beats (`2.4s–3.8s`) through `neutral`, `explaining`, `looking_right`, `stressed`, `thinking`, `pointing_b` / `explaining_chart_right` (when a right-column card is present—never pointing away to the left into empty space), `pointing_a` / `pointing_b` (when comparing without a right card), and `confident` (`confident` always keeps intact round glasses with raised left brow / lowered right brow). Modulate mouth openness dynamically with adaptive RMS `speech_levels` (including outro) and natural syllable cadence while speaking, keep a clean round head silhouette with zero protruding nose on `thinking`, and keep `GEMINI.md` concise and static.
- **Files:** `engine/renderer/finley_rig.py`, `engine/renderer/audio_mixer.py`, `engine/renderer/compositor.py`, `engine/agents/editor_agent.py`, `engine/agents/director_gate.py`, `main.py`, `config/learned_edit_rules.md`

### 2026-12-06 19:33 IST — True Horizontal Centering (x=540), Balanced Vertical Bands & Full-Bleed Edge Gate
- **Scope:** `Shorts`
- **Trigger / Symptom:** Asymmetric `x_min=80, x_max=900` safe zone shifted `@MARGINOFMATH`, serif headlines, caption pills, and centered Finley 50 px left (`x=490`), while `y_min=220, caption_y=1365` left excess bottom void.
- **Permanent Rule:** Keep horizontal safe bounds symmetric (`x_min=90, x_max=990`, center `540`) and balance vertical bands (`y_min=200, caption_y=1460`) on `1080x1920`. Center `@MARGINOFMATH`, headlines, grocery shelf columns, and 2–3 word `#E0A938`-highlighted caption pills via measured bounding-box widths (`x = (canvas_width - bbox_width) / 2`), keep Finley centered on `hook`/`outro` and eased left during explanation/comparison beats, and enforce horizontal-center + full-bleed Warm Editorial Ivory corner checks in `evaluate_director_gate` while preserving 3 Shorts/day + 2 weekly episodes.
- **Files:** `config/themes/money_psychology/theme.yaml`, `engine/renderer/design_tokens.py`, `engine/renderer/compositor.py`, `engine/agents/director_gate.py`, `config/learned_edit_rules.md`

### 2026-12-07 14:45 IST — Batch 1: Frame-1 Hook Contrast Snap & 2–3 Word Gold Captions with Tabular Numerals
- **Scope:** `Shorts`
- **Trigger / Symptom:** Frame-1 choice cards used pale `#F0EEE6` plates with `0.12s` staggered fly-in offsets, spoken hooks allowed soft setups, and captions highlighted a single word at a time without tabular numerals (`tnum`) or strict anti-wall-of-text windowing.
- **Permanent Rule:** On Frame 1 (`t=0.0s`, `0.0-2.0s`), snap high-contrast `#1F1E1D` ink clash cards into place immediately with zero slow fade-ins or stagger delays, contrasting `#D97757` (terracotta loss/trap) vs. `#2A8C82` (teal smart counter-move) bold dollar/rate/percentage anchors and a center `#E0A938` `VS` divider, while Finley (round glasses always intact) begins active mouth-sync immediately on frame 0 and spoken hooks lead on word 1 with a concrete financial contradiction or dollar stake (never soft question openers). Render lower-zone captions strictly as 2–3 word chunks with 2–3 word `#E0A938` gold active emphasis and `tnum` tabular numerals (`draw_tabular_text`), preserving `1080x1920` full-bleed Warm Editorial Ivory (`#FAF9F5`/`#F0EEE6`), centered-hook -> left-explanation -> centered-outro choreography, zero meta-stamps, and the 3 Shorts/day (`08:00`, `16:00`, `00:00` IST) + 2 long-form/week (Wed & Sat `20:47` IST) schedule.
- **Files:** `engine/renderer/compositor.py`, `engine/renderer/audio_mixer.py`, `engine/agents/editor_agent.py`, `engine/agents/script_packaging_rules.py`, `config/themes/money_psychology/script_prompt.md`, `config/themes/money_psychology/critic_prompt.md`, `.agents/rules/script-and-packaging.md`, `main.py`, `config/learned_edit_rules.md`

### 2026-12-07 14:55 IST — Batch 2: Subscriber-Converting Single-Takeaway Endings, Topic Variety & Explainer Funnel
- **Scope:** `Shorts`
- **Trigger / Symptom:** Shorts ended on generic passive questions, rotated over an 8-topic bottleneck (`hidden_fees` heavy), and uploaded identical 9-hashtag boilerplate without linking Shorts to companion 3–4 minute explainers.
- **Permanent Rule:** End Shorts on a crisp single-takeaway financial insight or recurring `"Margin Rule:"` payoff (never a passive `?` sign-off, verbal `"subscribe"` plea, or banned meta-stamp); enforce topic/angle variety across all 6 `topic_pillar`s by excluding recent `topic_id`s, immediately preceding `topic_pillar`/`bucket`, and recent closing lines; and pair every Short upload in `engine/agents/uploader_agent.py` with the best-matching long-form explainer from `memory/longform.json` alongside varied, non-repetitive US/UK search/browse tags and 4–5 rotated hashtags while preserving Batch 1 hook/caption rules, full-bleed `1080x1920` Warm Editorial Ivory (`#FAF9F5`/`#F0EEE6`), Finley's rig/choreography, and the `3 Shorts/day` + `2 long-form/week` schedule.
- **Files:** `engine/renderer/closing.py`, `engine/agents/editor_agent.py`, `engine/agents/script_agent.py`, `engine/agents/critic_agent.py`, `engine/agents/script_packaging_rules.py`, `engine/agents/director_gate.py`, `engine/agents/topic_agent.py`, `engine/agents/uploader_agent.py`, `engine/agents/strategy_store.py`, `config/themes/money_psychology/theme.yaml`, `config/themes/money_psychology/script_prompt.md`, `config/themes/money_psychology/critic_prompt.md`, `.agents/rules/script-and-packaging.md`, `config/learned_edit_rules.md`

### 2026-12-07 15:05 IST — Batch 3: Conditional 7–9m Long-Form, 8–9m Pilot & CSV-Seeded Retention Scoring
- **Scope:** `Global`
- **Trigger / Symptom:** Long-form episodes were locked to a single 3–4 minute window without depth gating or 8–9 minute AVD pilot evaluation, and analytics scoring ignored Stayed-to-Watch (`engagedViews / views`), subscriber conversion per 1,000 engaged views, and historical CSV findings.
- **Permanent Rule:** Keep tighter long-form topics at 4–5 minutes (`240–300s`) with zero filler, and target 7–9 minutes (`420–540s`) ONLY after evaluating the designated single 8–9 minute pilot (`pilot-8-9m-2026-12` on `money-01` debt/cash or `money-35` true hourly rate) and ONLY when a topic genuinely requires 3+ distinct stages (`Setup & Trap` -> `Step-by-Step Math/Simulation` -> `Edge Cases & Decision Rule`). Score Shorts (`SHORTS_FEED`) and long-form explainers separately, prioritizing Stayed-to-Watch / Engaged Views (`engagedViews / views` + early retention) and `subscribersGained` per 1,000 engaged views, rewarding strong debt/cash and true-hourly-rate math, penalizing low-stayed hooks (abstract inflation / BOGO framing), and distinguishing hook survival from mid-video retention (as in bulk-buy math) while keeping all locked `1080x1920` Warm Editorial Ivory, Finley rig, 2–3 word `#E0A938` caption, zero meta-stamp, and `3 Shorts/day` + `2 long-form/week` guardrails intact.
- **Files:** `analytics_loop.py`, `strategy_weights.json`, `engine/agents/strategy_store.py`, `engine/weekly_episode.py`, `engine/agents/uploader_agent.py`, `config/themes/money_psychology/theme.yaml`, `config/themes/money_psychology/longform_prompt.md`, `config/learned_edit_rules.md`

## Performance Loop Observations
<!-- Automated SHORTS_FEED and CSV-seeded summaries; locked visual/brand/schedule rules above are immutable. -->
- `2026-12-07` [topic_pillar:savings_vs_investing] CSV-seeded prior: reward strong debt-vs-cash-buffer math (high stayed-to-watch and subscriber conversion; weight=0.30).
- `2026-12-07` [topic_pillar:hidden_fees] CSV-seeded prior: reward true-hourly-rate after commute/overhead and concrete fee math (strong conversion; weight=0.28).
- `2026-12-07` [topic_pillar:inflation_drag] CSV-seeded prior: penalize abstract high-level inflation framing with low stayed-to-watch hooks; use concrete dollar clashes (floor weight=0.15).
- `2026-12-07` [topic_pillar:unit_price_math] CSV-seeded prior: distinguish hook survival from mid-video retention in bulk-buy math (hooks survive, tighten middle proof pacing; weight=0.16).
- `2026-12-07` [hook_pattern:numeric_paradox] CSV-seeded prior: penalize low-stayed BOGO / abstract percentage framing while keeping exploration above floor (weight=0.16).

