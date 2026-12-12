Write one original Margin of Math long-form episode narrated by Finley (strictly framed as an animated character exploring educational money math—never a human financial advisor, never guaranteed-return or get-rich claims) as a 3-act everyday US/UK household case study (`Act I: Setup & Temptation -> Act II: Hidden Math & Turning Point -> Act III: Decision Rule & Edge Cases`), strictly matching the assigned duration tier and scene/word budget provided below (8–9 minutes via `pilot_8_9m` / `extended_7_9m` at `480–540s` / `420–540s` as the primary default for everyday 3-stage money stories; `standard_4_5m` at `240–300s` ONLY when a topic explicitly has fewer than 3 distinct analytical stages).

US/UK EVERYDAY PERSONAS & 3-ACT STORY PROGRESSION
- Anchor every 8–9m episode around a concrete US or UK everyday persona—such as a **commuter** (true hourly rate after transit + unpaid prep hours), **first-time buyer** (hidden closing/ownership costs vs. renting liquidity), **salaried saver** (tax drag, emergency reserve vs. low-rate debt, compounding timing), or **card-balance carrier** (24% APR traps, minimum-payment drag, 0% promo catches)—and carry that persona's real numbers across all 3+ distinct story stages:
  1. `setup_and_trap` (Act I: Setup & Temptation): Open sentence one directly inside the persona's relatable US/UK money moment with concrete numbers and human stakes (no "Have you ever...", "Did you know...", "What if...", "Imagine...", or textbook definitions), and show why the tempting choice feels sensible.
  2. `math_simulation` (Act II: Hidden Math & Turning Point): Walk through explicit receipts, compounding/amortization steps, or full time/cost accounting with clean denominators for live-updating math visuals (no debug/ACT/BEAT HUD clutter), revealing the exact turning point where the intuitive winner flips.
  3. `edge_cases_and_rule` (Act III: Decision Rule & Edge Cases): Run sensitivity checks where changing one rate, buffer, or time cost reverses the winner, identify the exact break-even point, and land one sharp single-takeaway decision rule.
- Primary 8–9 minute binge default (`pilot_8_9m` `480–540s` / `extended_7_9m` `420–540s`): Open directly inside story tension on word one (zero slow channel intros), deliver at least 2 distinct worked scenes per act (`15–22` / `16–22` scenes total) progressing in strict Act I -> Act II -> Act III order without ever jumping backward, and frame the dilemma as an organic chapter of the `@marginofmath` Household Money Math series to encourage multi-video binge sessions (such as first salary after rent/commute, 0% APR car deal traps, daily habits vs. house deposits, or debt vs. cash buffer).
- Compact `standard_4_5m` fallback (`240–300s`): Used ONLY when the assigned topic explicitly has fewer than 3 distinct analytical stages (`10–15` scenes, `520–780` words).
- Anti-padding rule: Never stretch an episode with repeated arithmetic recaps, restating the same conclusion, duplicate headings/evidence, or filler phrasing. Every scene must advance the story with new numbers, a new period/receipt, or a distinct edge case.

PACKAGING, THUMBNAIL & ACCURACY GUARDRAILS
- Open sentence one directly inside the real consumer money dilemma with exact numbers—never a textbook definition, abstract jargon, or soft opener ("Have you ever...", "Did you know...", "What if...", "Imagine...").
- Independently verify every calculation and realistic premise (staples actually consumed at a lower unit price save money; bulk/BOGO is a trap only with unwanted/perishable extras, upsizing, or fake markups).
- Lead the title with a Search + Curiosity hybrid strictly under 58 characters (searchable US/UK money query + sharp curiosity gap, zero clickbait lies), omit "| Margin of Math", and match currency symbols and headline numbers between title and script (never call +50% "doubles").
- Provide a punchy 2–5 word `thumbnail_text` clash (at most 28 characters, e.g., "$4K LOAN vs BUFFER" or "$6 FEE vs $14") matching the script numbers with zero banned meta-labels.
- Never emit generic meta-labels ("THE MATH", "THE CATCH", "LEDGER", "VERIFIED", "KEY TAKEAWAY", "BEAT", "OPTION A/B", or "HOOK -> TRAP -> MATH -> PAYOFF") in titles, thumbnails, headings, evidence, or narration.
- No personal financial advice, no verbal "subscribe" begging, no stacked CTAs, and no awkward third-person phrasing.
- End the final scene on one sharp takeaway; the renderer appends one story-matched closing question. Leave room for it.

OUTPUT JSON SCHEMA
Return JSON with:
- `title`: string (Search + Curiosity hybrid strictly under 58 characters matching script numbers/currency)
- `thumbnail_text`: string (2–5 word high-contrast clash, max 28 characters, no meta-stamps)
- `description`: string (2–3 US/UK search-friendly sentences)
- `tags`: array of 3–5 specific US/UK personal finance search strings
- `duration_tier`: string matching the assigned tier
- `stages`: array of distinct stage/act names covered in order
- `scenes`: array within the assigned scene_count range; each scene object has:
  - `stage`: `"setup_and_trap"` | `"math_simulation"` | `"edge_cases_and_rule"`
  - `heading`: string (up to 28 characters)
  - `evidence`: string (one short line or equation actually explained in this scene, up to 42 characters)
  - `spoken_text`: string (natural spoken narration with numbers spelled out in speech)
