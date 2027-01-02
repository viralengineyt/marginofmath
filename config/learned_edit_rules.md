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

### 2026-12-07 15:15 IST — Batch 4: Everyday Storyline Engine, Watch-Hour Ramp & Pre-Feb 1 YPP Readiness
- **Scope:** `Global`
- **Trigger / Symptom:** Final 56-day sprint (`2026-12-07` to `2027-02-01`) requires deeper everyday US/UK story arcs across Shorts and long-form, stronger watch-hour packaging toward 4,000 public hours, and explicit pre-Feb 1 YPP readiness checks.
- **Permanent Rule:** Ground everyday US/UK household money scripts (commuting vs. real hourly pay, low-rate debt vs. cash buffer, rent/mortgage trade-offs, hidden fees/subscriptions) in a human stake, turning point, and single-takeaway payoff: structure Shorts at `45–55s` (`final_duration_sec: [45, 55]`, `duration_sec: [40.0, 51.0]`, `112–138` spoken words across `3/day` at `08:00`/`16:00`/`00:00` IST) as focused story beats linked to companion explainers, and structure long-form explainers as 3-act case studies (`Act I: Setup & Temptation -> Act II: Hidden Math & Turning Point -> Act III: Decision Rule & Edge Cases`) honoring `4–5m` vs. conditional `7–9m` depth with zero bloat. Package long-form releases with custom `1280x720` contrast thumbnails, `0:00` chapter timestamps, Shorts-to-explainer Related Video handoffs, and optional 3rd weekly slot support (`--slot bonus` alongside Wed & Sat `20:47` IST) to ramp qualified public long-form watch hours toward `4,000` before `2027-02-01` (Shorts Feed watch time excluded). Enforce YPP originality/non-repetitive hygiene (unique scenarios, key numbers, hooks, titles, tags) and confirm **2-Step Verification** is enabled in YouTube Studio's **Earn** tab before Feb 1, 2027, while preserving `1080x1920` full-bleed Warm Editorial Ivory (`#FAF9F5`/`#F0EEE6`), Finley (`assets/finley_character_sheet.png` round glasses, active mouth-sync, Center Hook -> Left Explanation -> Center Outro), 2–3 word `#E0A938` gold-highlighted captions, zero meta-stamps, and non-verbal/single-takeaway endings.
- **Files:** `config/themes/money_psychology/theme.yaml`, `config/themes/money_psychology/topic_prompt.md`, `config/themes/money_psychology/script_prompt.md`, `config/themes/money_psychology/longform_prompt.md`, `config/themes/money_psychology/critic_prompt.md`, `engine/agents/topic_agent.py`, `engine/agents/script_agent.py`, `engine/agents/critic_agent.py`, `engine/agents/editor_agent.py`, `engine/agents/director_gate.py`, `engine/agents/uploader_agent.py`, `engine/agents/strategy_store.py`, `engine/orchestrator.py`, `engine/weekly_episode.py`, `.github/workflows/weekly_episode.yml`, `analytics_loop.py`, `strategy_weights.json`, `config/learned_edit_rules.md`

### 2026-12-07 16:05 IST — Primary 8–9 Minute Default for 3-Stage Long-Form Explainers
- **Scope:** `Weekly Landscape`
- **Trigger / Symptom:** Long-form generation and `--tier auto` defaulted to 4–5 minutes (`standard_4_5m`) behind a narrow topic allowlist and pre-rollout AVD gate instead of prioritizing 8–9 minute watch-hour explainers before Feb 1, 2027.
- **Permanent Rule:** Default long-form generation, CLI runs (`main.py`, `engine/weekly_episode.py`), and `.github/workflows/weekly_episode.yml` (when `--tier` is omitted or `auto`) to the 8–9 minute tier (`pilot_8_9m` `480–540s` / `extended_7_9m` `420–540s`) for everyday 3-stage US/UK money stories, falling back to `standard_4_5m` (`240–300s`) only when a topic explicitly has fewer than 3 distinct analytical stages (`depth_stages < 3`, `< 3` stages, `warrants_extended: false`, or `compact_topic_ids` such as `shipping-threshold`). Enforce strict Act I -> Act II -> Act III (`setup_and_trap` -> `math_simulation` -> `edge_cases_and_rule`) monotonic stage coverage (`>= 2` worked scenes per act) and unique headings/evidence with zero filler or padded repetition, while preserving all `1080x1920` (9:16) Short, Finley (`assets/finley_character_sheet.png` round glasses & active mouth-sync), Warm Editorial Ivory (`#FAF9F5`/`#F0EEE6`), 2–3 word `#E0A938` gold caption, zero meta-stamp, and non-verbal/single-takeaway ending guardrails.
- **Files:** `main.py`, `engine/weekly_episode.py`, `config/themes/money_psychology/theme.yaml`, `config/themes/money_psychology/topics.json`, `config/themes/money_psychology/longform_prompt.md`, `.github/workflows/weekly_episode.yml`, `.agents/rules/script-and-packaging.md`, `tests/test_batch3_longform_and_analytics.py`, `tests/test_batch4_sprint_rollout.py`, `config/learned_edit_rules.md`

### 2026-12-07 18:25 IST — Clutter-Free Warm Ivory Long-Form Story Overhaul & Zero Cache-Overlap Lock
- **Scope:** `Weekly Landscape`
- **Trigger / Symptom:** Long-form landscape frames rendered dark-slate `pilot_art` with an unrelated soap bottle, mutated `@lru_cache` background images in place (causing overlapping scene titles), and cluttered slides with top-right `ACT`/`BEAT` HUD tags/bars, `KEY TAKEAWAY` counters, heavy `OPTION A/B` dark boxes, and duplicate bottom evidence plates.
- **Permanent Rule:** Render normal/sample long-form explainers (`pilot=False`) on full-bleed Warm Editorial Ivory (`#FAF9F5` / `#F0EEE6`) story backdrops with a clean left-aligned editorial serif heading, crisp `1px` hairline divider, Finley grounded on the left (round glasses, `#1D5CE6` tie, active mouth-sync), one calm non-colliding Warm Ivory story/comparison plate (zero top-right `ACT`/`BEAT` HUD tags/bars, zero `KEY TAKEAWAY` counters, zero `OPTION A/B` boxes, zero duplicate bottom plates, and zero `progress_bar` overlays outside legacy `pilot=True`), and 2–3 word `#E0A938` gold-highlighted captions positioned cleanly to the right of Finley (`cx=1230, y=945`). Never mutate cached `set_art` images in place (`.copy()` when `pilot=True`), keep pure everyday US/UK money storylines across both 45–55s Shorts (`3/day`) and 8–9m explainers (`480–540s` / `420–540s`) with single sharp takeaway endings and Related Video handoffs, and preserve all `1080x1920` Short and Finley choreography guardrails.
- **Files:** `engine/weekly_episode.py`, `engine/renderer/speech_graphics.py`, `engine/renderer/closing.py`, `config/themes/money_psychology/longform_prompt.md`, `config/themes/money_psychology/script_prompt.md`, `config/themes/money_psychology/critic_prompt.md`, `tests/test_batch4_sprint_rollout.py`, `config/learned_edit_rules.md`

### 2026-12-07 19:50 IST — Signature Self-Experimenting 1280x720 Long-Form Thumbnails & CTR Loop
- **Scope:** `Weekly Landscape`
- **Trigger / Symptom:** Single static thumbnail template lacked CTR experimentation, impression-weighted learning against the `1.49%` baseline CTR, and strict 2–4 word / bottom-right duration-badge safe-zone checks.
- **Permanent Rule:** Generate `1280x720` long-form thumbnails via deterministic Pillow archetypes (`split_contrast`, `stake_callout`, `three_panel_arc`, `meter_verdict`) featuring Finley (round glasses clearly visible), `2–4` bold words/numbers max with high-contrast outlines, zero banned meta-stamps, and strict clearance from frame edges (`48 px`) and the bottom-right duration badge (`1060..1280, 610..720`). Attach `thumbnail_archetype` / `thumbnail_variant` on upload (`analytics_state.json`, `memory/longform.json`), avoid consecutive repeats, and update bounded `[0.15, 0.45]` weights in `strategy_weights.json` via `analytics_loop.py` scored against the `1.49%` baseline CTR (`exploration_floor = 0.15`) while preserving all `1080x1920` Short, Finley, caption, and schedule guardrails.
- **Files:** `engine/renderer/thumbnail.py`, `engine/weekly_episode.py`, `engine/agents/strategy_store.py`, `engine/agents/uploader_agent.py`, `analytics_loop.py`, `strategy_weights.json`, `main.py`, `tests/test_batch4_sprint_rollout.py`, `config/learned_edit_rules.md`

### 2026-12-08 14:55 IST — Reconcile Story-Driven Short Review Rules with Anti-Clutter Guardrails
- **Scope:** `Shorts`
- **Trigger / Symptom:** GitHub Actions failed all 4 script attempts because `validate_script` and `critic_prompt.md` rejected valid 45–55s everyday story Shorts for lacking a rigid 22-character `choices` array or a mandatory 2–4 word `badge_text`, even when sentence one already established a concrete financial contrast/stake.
- **Permanent Rule:** For story-driven everyday money-math Shorts (`story_mode=True` or `story_arc="everyday_45_55s"` outside assigned retention trials), treat `choices` and opening `badge_text` as optional whenever sentence one already presents a clear financial contrast or dollar/rate/time stake (`story_hook_words: [4, 13]`, `story_hook_max_sec: 3.5`); when supplied, enforce anti-clutter/anti-overlap caps (`badge_text <= 34` chars and `<= 6` words, `choices` = 2 distinct labels `<= 30` chars each), compound English number matching in `validate_title_and_math_consistency`, `108–142` spoken story words for `45–55s` pacing, and all locked `1080x1920` Warm Editorial Ivory (`#FAF9F5`/`#F0EEE6`), Finley (`assets/finley_character_sheet.png` round glasses, active mouth-sync, Center Hook -> Left Explanation -> Center Outro), 2–3 word `#E0A938` gold captions, zero meta-stamps, and non-verbal/single-takeaway endings.
- **Files:** `engine/agents/critic_agent.py`, `engine/agents/script_agent.py`, `engine/agents/script_packaging_rules.py`, `engine/agents/editor_agent.py`, `engine/renderer/compositor.py`, `config/themes/money_psychology/theme.yaml`, `config/themes/money_psychology/script_prompt.md`, `config/themes/money_psychology/critic_prompt.md`, `config/learned_edit_rules.md`

### 2026-12-08 21:30 IST — Resilient 503/429 Exponential Backoff, Jitter & Automatic Model Fallback
- **Scope:** `Global`
- **Trigger / Symptom:** GitHub Actions Short runs failed under transient Gemini `503 UNAVAILABLE` / high-demand spikes and `429` rate limits, compounded when `topic`/`metadata` configured `fallback == primary` or callers omitted fallback arguments.
- **Permanent Rule:** Detect `408`/`429`/`500`/`502`/`503`/`504` status codes and `"unavailable"`/`"high demand"`/`"resource_exhausted"`/`"overloaded"` messages in `engine/llm_client.py`, retry with exponential backoff + random jitter (`2s, 4s, ... + [0.25s, 1.75s]`), and automatically switch across deduplicated cross-model fallbacks (`gemini-3.8-flash` <-> `gemini-3.5-flash-lite`) when a model keeps returning transient errors, while keeping all story-friendly Short validation (`validate_script` tolerant of `badge_text=None` and absent `choices`/`badge_text` when an opening stake is present) and locked `1080x1920` Warm Editorial Ivory, Finley rig, 2–3 word `#E0A938` gold captions, zero meta-stamps, and non-verbal/single-takeaway endings intact.
- **Files:** `engine/llm_client.py`, `config/models.yaml`, `engine/agents/critic_agent.py`, `engine/agents/director_agent.py`, `engine/weekly_episode.py`, `engine/orchestrator.py`, `config/learned_edit_rules.md`

### 2026-12-11 19:50 IST — Unified Video Generation & Parallel Decoupled YouTube / Instagram Reels Publishing
- **Scope:** `Global`
- **Trigger / Symptom:** Scheduled and manual runs generated and uploaded solely to YouTube inside single monolithic jobs, blocking multi-platform distribution and forcing video regeneration on single-platform retries.
- **Permanent Rule:** Generate each verified video bundle (`video.mp4`, `metadata.json`, optional `thumbnail.png`) once via `engine/pipeline.py` and `.github/workflows/video_pipeline.yml` (invoked on schedule by `daily_short.yml` and `weekly_episode.yml` and directly via `workflow_dispatch`), then route independently to parallel, decoupled `publish_youtube` and `publish_instagram` jobs (`platforms`: `both | youtube | instagram | none`) with `source_run_id` / `--publish-only` artifact reuse so single-platform re-runs never regenerate media and a failure or stop in one platform never blocks the other. Publish Instagram Reels via Meta Graph API Unified Login (`META_ACCESS_TOKEN`, `META_IG_ACCOUNT_ID`: `REELS` container -> `status_code == FINISHED` polling -> `media_publish`), skipping cleanly on missing secrets, unready media, or incompatible `longform` 16:9 runs, and enforcing clean Instagram captions (no YouTube links/`#Shorts`/wording, no verbal `"subscribe"` begging, no stacked CTAs, zero banned meta-stamps). Preserve `1080x1920` Warm Editorial Ivory (`#FAF9F5`/`#F0EEE6`), Finley (`assets/finley_character_sheet.png` round glasses, active mouth-sync, Center Hook -> Left Explanation -> Center Outro), 2–3 word `#E0A938` gold captions, zero meta-stamps, non-verbal/single-takeaway endings, and the `3 Shorts/day` + `2 long-form/week` cadence.
- **Files:** `.github/workflows/video_pipeline.yml`, `.github/workflows/daily_short.yml`, `.github/workflows/weekly_episode.yml`, `engine/pipeline.py`, `engine/agents/instagram_uploader.py`, `engine/agents/uploader_agent.py`, `engine/orchestrator.py`, `engine/weekly_episode.py`, `main.py`, `GEMINI.md`, `config/learned_edit_rules.md`

### 2026-12-11 20:38 IST — Open-Weight Multi-Provider LLM Router & Parallel Dispatch Concurrency
- **Scope:** `Global`
- **Trigger / Symptom:** Gemini-only inference hit transient `503`/`429` limits and manual `workflow_dispatch` runs queued behind single-slot concurrency groups.
- **Permanent Rule:** Route agent LLM calls via `engine/open_llm.py` and `config/models.yaml` (`open:reasoning` / `open:fast`) across free OpenAI-compatible open-weight providers (GitHub Models via `GITHUB_MODELS_TOKEN`/`github.token`, keyless OVHcloud, Groq, NVIDIA, OpenRouter `:free`, Mistral, SambaNova, Cloudflare Workers AI, Z.ai, and open-weight Gemma), enforcing open-weight family checks, daily-cap skipping, and JSON self-repair. Keep `workflow_dispatch` concurrency groups scoped to `github.run_id` across `video_pipeline.yml`, `daily_short.yml`, and `weekly_episode.yml` so multiple manual runs execute in parallel while preserving `1080x1920` Warm Editorial Ivory, Finley rig/choreography, 2–3 word `#E0A938` gold captions, zero meta-stamps, and non-verbal/single-takeaway endings.
- **Files:** `engine/open_llm.py`, `engine/llm_client.py`, `config/models.yaml`, `.github/workflows/video_pipeline.yml`, `.github/workflows/daily_short.yml`, `.github/workflows/weekly_episode.yml`, `GEMINI.md`, `config/learned_edit_rules.md`

### 2026-12-12 18:15 IST — Resilient Fallback, Story Archetypes, 4 Thumbnail Archetypes & 3/Week Long-Form Schedule
- **Scope:** `Global`
- **Trigger / Symptom:** Needed unified OpenAI-compatible `OPENWEIGHTS_*` fallback after Gemini retry exhaustion, Frame-1 Mute Contrast when `choices` is omitted, canonical 4-archetype thumbnails (`split_contrast`, `bold_number_prop`, `triptych_arc`, `diegetic_meter`), live-updating long-form math visuals, optional Instagram 3:4 (`1080x1440`) center-safe bounds, YPP animated-character compliance, and Tue/Thu/Sat `20:47` IST (`'17 15 * * 2'`, `'17 15 * * 4'`, `'17 15 * * 6'`) long-form cadence.
- **Permanent Rule:** Fall back to `OPENWEIGHTS_API_KEY`/`OPENWEIGHTS_BASE_URL`/`OPENWEIGHTS_MODEL` only after Gemini `ServerError`/`ClientError`/503/429 retries exhaust; synthesize Frame-1 Mute Contrast when story Shorts omit `choices` and structure stories inside real US/UK life-stage dilemmas (first salary after rent/commute, 0% APR car deal, daily habit vs. house deposit, debt vs. cash buffer) as escalation rungs or chain-of-fixes with semantic audio-visual sync; trim inter-sentence TTS silences to `0.08–0.14s` breaths with pitch-preserved `1.05–1.08x` tempo, subtle `-28 dB` rhythmic bed, and `1.00x -> 1.05x` FFmpeg camera push-ins + reveal punch-ins without text/pill collisions; enforce Search+Curiosity titles `<= 58` chars, `split_contrast`/`bold_number_prop`/`triptych_arc`/`diegetic_meter` thumbnails (`2–4` words, zero title repeat, duration-badge safe-zone, Finley glasses visible) tuned against `1.49%` CTR, `>= 3x` median streak-winner follow-up variations, optional `instagram_3_4_safe` (`1080x1440`) framing, pre-publish YPP & dedup gating, and `3 Shorts/day` + `3 Long-form/week` (Tue/Thu/Sat `20:47` IST).
- **Files:** `engine/llm_client.py`, `engine/agents/script_packaging_rules.py`, `engine/agents/script_agent.py`, `engine/agents/critic_agent.py`, `engine/agents/editor_agent.py`, `engine/agents/director_agent.py`, `engine/agents/director_gate.py`, `engine/agents/topic_agent.py`, `engine/agents/script_memory.py`, `engine/agents/strategy_store.py`, `engine/agents/uploader_agent.py`, `engine/pipeline.py`, `engine/renderer/audio_mixer.py`, `engine/renderer/compositor.py`, `engine/renderer/thumbnail.py`, `engine/renderer/design_tokens.py`, `engine/weekly_episode.py`, `analytics_loop.py`, `strategy_weights.json`, `.github/workflows/weekly_episode.yml`, `.github/workflows/video_pipeline.yml`, `config/themes/money_psychology/theme.yaml`, `config/themes/money_psychology/script_prompt.md`, `config/themes/money_psychology/longform_prompt.md`, `config/learned_edit_rules.md`

### 2026-12-12 19:25 IST — Human-First Finley Voice, Conversational Titles & Clean Metadata Lock
- **Scope:** `Global`
- **Trigger / Symptom:** Scripts, titles, and descriptions risked AI-slop clichés, repetitive "Why ..." / colon-heavy SEO title structures, back-to-back identical hook openings, and multi-tag YouTube/Instagram footers.
- **Permanent Rule:** Write Finley for the ear as one narrator talking to "you", with natural contractions, short sentences and concrete money details (no invented named characters or weather scene-setting); reject banned AI clichés (`"Let's dive in"`, `"In today's video"`, `"Here's the catch"`, `"Imagine this"`, `"Moreover"`, `"Crucially"`, `"Delve"`, `"Game-changer"`, `"Unlock"`, `"Picture this"`, textbook definitions) across Shorts (`76–120` words, `35–55s`) and 8–9m long-form episodes. Enforce conversational curiosity-driven titles `<= 58` chars (no `"X vs Y: The Truth!"` or colon-heavy SEO templates), track `title_pattern` and `opening_structure` in `memory/recent_scripts.json` to prevent consecutive repeats, keep YouTube descriptions to 2–3 plain-English sentences with at most 3 hashtags, and keep Instagram Reels captions to 1–2 save-worthy sentences with zero YouTube wording or subscribe CTAs while keeping all locked `1080x1920` Warm Editorial Ivory, Finley rig/choreography, 2–3 word `#E0A938` gold captions, and deterministic Pillow + FFmpeg workflows intact.
- **Files:** `engine/agents/script_packaging_rules.py`, `engine/agents/script_memory.py`, `engine/agents/topic_agent.py`, `engine/agents/script_agent.py`, `engine/agents/critic_agent.py`, `engine/agents/uploader_agent.py`, `engine/agents/instagram_uploader.py`, `engine/weekly_episode.py`, `main.py`, `engine/pipeline.py`, `config/themes/money_psychology/theme.yaml`, `config/themes/money_psychology/script_prompt.md`, `config/themes/money_psychology/critic_prompt.md`, `config/themes/money_psychology/topic_prompt.md`, `config/themes/money_psychology/longform_prompt.md`, `.agents/rules/script-and-packaging.md`, `config/learned_edit_rules.md`

### 2026-12-15 18:35 IST — Universal Behavioral Money Math Purity, Single-Niche Focus & 20-Hour Seed-Delay Guardrail
- **Scope:** `Global`
- **Trigger / Symptom:** Country-specific tax/retirement jargon (`401k`, `IRA`, `ISA`) or named banks narrow global TAM, while side-channel fragmentation or panic-deleting during YouTube's 10–20h indexing delay harms watch-hour accumulation.
- **Permanent Rule:** Never name specific banks, central banks, financial institutions, or country-specific tax/retirement rules (`401k`, `IRA`, `ISA`, `IRS`, `HMRC`, local tax codes) in Shorts, long-form episodes, titles, or metadata; anchor 100% in universal behavioral money math (percentage fee drag, `age 25 vs. 35` compounding, minimum-payment debt traps, inflation erosion, shrinkflation/unit-price illusions, subscription creep, financing vs. cash opportunity cost, mental accounting) with clean `$` examples. Keep 100% of production focused on `@marginofmath` (never fragment watch hours across side channels), and NEVER delete or double-post uploads during YouTube's normal 10–20 hour algorithmic indexing delay.
- **Files:** `engine/agents/script_packaging_rules.py`, `engine/agents/script_agent.py`, `engine/weekly_episode.py`, `engine/pipeline.py`, `config/learned_edit_rules.md`

### 2026-12-18 19:30 IST — Human Cadence & Anti-Slop Narration
- **Scope:** `Shorts`
- **Trigger / Symptom:** Owner heard Shorts "talking non-stop" with a long dead gap between "Margin Rule:" and the rule. Audit: identical ~0.8s gaps after every sentence, ~1.4s of silence after "Margin Rule:", the rule said twice (payoff + closing card), invented narrated characters ("Elias stares at his laptop"), weather openers and filler ("quietly costs", "sneaky markup", "Here's the honest comparison", "Wait—look at").
- **Permanent Rule:** Narrate as one person talking to "you": sentences of 6–12 words (none over 18) with at most one dollar figure each, 45–55 spoken words per Short plus the Margin Rule (31–35s), no invented named characters, no weather/mood scene-setting, no "quietly"/"sneaky"/"hiding in plain sight"/"Here's the honest comparison"/"Wait—look at"/"The Margin Rule is simple". The closing card says the Margin Rule once, in the same breath as "Margin Rule:"; if the payoff also says it, the renderer drops it from the payoff (reviewers must not reject for either). Sentence length is writer guidance, not a review rejection. Audio uses human cadence (varied ~0.4–0.65s sentence pauses, breaths at commas/colons, no hook speed-up).
- **Files:** `engine/renderer/audio_mixer.py`, `engine/renderer/closing.py`, `engine/agents/editor_agent.py`, `engine/agents/script_agent.py`, `engine/renderer/remotion_bridge.py`, `remotion/src/Scenes.tsx`, `config/themes/money_psychology/script_prompt.md`, `config/themes/money_psychology/critic_prompt.md`, `config/themes/money_psychology/theme.yaml`

### 2026-12-20 08:40 IST — Recurring script gate failure
- **Scope:** `Shorts`
- **Trigger / Symptom:** Recurring script gate failure
- **Permanent Rule:** Open sentence one with exact numbers or a concrete price/time comparison.
- **Files:** `engine/agents/director_gate.py`

### 2026-12-20 17:09 IST — Recurring script gate failure
- **Scope:** `Shorts`
- **Trigger / Symptom:** Recurring script gate failure
- **Permanent Rule:** Beat 4 (revelation) unique spoken words (9) cannot be fewer than on-screen card words (12); deliver original narration beyond card labels.
- **Files:** `engine/agents/director_gate.py`

### 2026-12-22 08:53 IST — Recurring script gate failure
- **Scope:** `Shorts`
- **Trigger / Symptom:** Recurring script gate failure
- **Permanent Rule:** Use this exact beat order: ['hook', 'escalation', 'pause', 'revelation', 'revelation', 'payoff'].
- **Files:** `engine/agents/director_gate.py`

### 2026-12-27 08:53 IST — Recurring script gate failure
- **Scope:** `Shorts`
- **Trigger / Symptom:** Recurring script gate failure
- **Permanent Rule:** Expected five or six beat objects.
- **Files:** `engine/agents/director_gate.py`

### 2026-12-30 17:22 IST — Recurring script gate failure
- **Scope:** `Shorts`
- **Trigger / Symptom:** Recurring script gate failure
- **Permanent Rule:** Beat 4 (revelation) unique spoken words (6) cannot be fewer than on-screen card words (7); deliver original narration beyond card labels.
- **Files:** `engine/agents/director_gate.py`

### 2026-12-31 08:56 IST — Recurring script gate failure
- **Scope:** `Shorts`
- **Trigger / Symptom:** Recurring script gate failure
- **Permanent Rule:** Short spoken-to-onscreen unique word ratio 1.36x is below 1.8x (anti-template commentary density check).
- **Files:** `engine/agents/director_gate.py`

### 2027-01-01 06:32 IST — Recurring script gate failure
- **Scope:** `Shorts`
- **Trigger / Symptom:** Recurring script gate failure
- **Permanent Rule:** Beat 3 (revelation) unique spoken words (7) cannot be fewer than on-screen card words (9); deliver original narration beyond card labels.
- **Files:** `engine/agents/director_gate.py`

## Performance Loop Observations
<!-- Automated SHORTS_FEED performance summaries; locked visual/brand/schedule rules above are immutable. -->
- `2027-01-02` [streak_winner:muhiQ3Pp020] Hit 5.6x short median views (200 vs median 36); queue fresh US/UK currency & escalated follow-up variations.
- `2027-01-02` [streak_winner:iIWtk0sbNmM] Hit 5.5x short median views (198 vs median 36); queue fresh US/UK currency & escalated follow-up variations.
- `2027-01-02` [streak_winner:cyY9z0c5R5w] Hit 4.7x short median views (169 vs median 36); queue fresh US/UK currency & escalated follow-up variations.
- `2027-01-02` [streak_winner:PXhbATrJ60I] Hit 4.6x short median views (167 vs median 36); queue fresh US/UK currency & escalated follow-up variations.
- `2027-01-02` [streak_winner:iXm-CMdR8YQ] Hit 3.7x short median views (134 vs median 36); queue fresh US/UK currency & escalated follow-up variations.
- `2027-01-02` [streak_winner:AtJwjfI025w] Hit 3.4x short median views (121 vs median 36); queue fresh US/UK currency & escalated follow-up variations.
- `2027-01-02` [streak_winner:_jbZ6eFm8X8] Hit 3.1x short median views (110 vs median 36); queue fresh US/UK currency & escalated follow-up variations.
- `2027-01-02` [outlier_clone:MnntuT3a3CU] Triggered 3x angle cloning (stayed_to_watch=100.0% (>=45.0%)); enqueued 1 deduplicated follow-up variations.
