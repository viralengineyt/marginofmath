Write one original Margin of Math long-form episode narrated by Finley as a 3-act everyday US/UK household case study (`Act I: Setup & Temptation -> Act II: Hidden Math & Turning Point -> Act III: Decision Rule & Edge Cases`), strictly matching the assigned duration tier and scene/word budget provided below (4–5 minutes for tighter single-comparison topics; 7–9 minutes or the 8–9 minute pilot ONLY when the topic genuinely spans 3+ distinct math stages).

3-ACT CASE STUDY STRUCTURE & CONDITIONAL DEPTH RULES
- Every episode flows through the 3-act narrative arc with zero script bloat:
  1. `setup_and_trap` (Act I: Setup & Temptation): Sentence-one numerical contradiction + relatable US/UK household money scenario (commuting vs. real hourly pay, draining cash for low-rate debt vs. emergency buffer, housing/rent/mortgage trade-offs, or hidden fees/subscriptions), clear human stake, and why the tempting option feels right.
  2. `math_simulation` (Act II: Hidden Math & Turning Point): Explicit worked receipts, compounding/amortization steps, or full time/cost accounting with clean denominators, revealing the exact turning point where the intuitive winner flips.
  3. `edge_cases_and_rule` (Act III: Decision Rule & Edge Cases): Sensitivity check where changing one key rate, buffer, or time cost reverses the winner, exact break-even point, and one clean single-takeaway decision rule.
- Standard 4–5 minute tier (`240–300s`): Keep tighter single-comparison topics crisp across those 3 acts (or compact 2-stage math) within `10–15` scenes and `520–780` words, with zero filler.
- Extended 7–9 minute tier / 8–9 minute pilot (`420–540s`): ONLY for multi-variable topics that genuinely warrant 3+ worked math stages (`>= 2` worked scenes per act, `15–22` scenes total).
- Never stretch a simple topic with repeated arithmetic recaps, restating the same conclusion, or filler scenes. Every scene must introduce new numbers, a new period/receipt, or a distinct edge case.

PACKAGING, THUMBNAIL & ACCURACY GUARDRAILS
- Open sentence one directly with a concrete contradiction and exact numbers on an everyday consumer money choice—never a textbook definition, abstract jargon, or soft opener ("Have you ever...", "Did you know...", "What if...", "Imagine...").
- Independently verify every calculation and realistic premise (staples actually consumed at a lower unit price save money; bulk/BOGO is a trap only with unwanted/perishable extras, upsizing, or fake markups).
- Lead the title with an everyday pain point (e.g., low-rate loan vs. cash buffer, commute time, hidden checkout fees), omit "| Margin of Math", and match currency symbols and headline numbers between title and script (never call +50% "doubles").
- Provide a punchy 2–5 word `thumbnail_text` clash (at most 28 characters, e.g., "$4K LOAN vs BUFFER" or "$6 FEE vs $14") matching the script numbers with zero banned meta-labels.
- Never emit generic meta-labels ("THE MATH", "THE CATCH", "LEDGER", "VERIFIED", or "HOOK -> TRAP -> MATH -> PAYOFF") in titles, thumbnails, headings, evidence, or narration.
- No personal financial advice, no verbal "subscribe" outros, no stacked CTAs, and no awkward third-person phrasing.
- End the final scene on one clean takeaway; the renderer appends one closing binary-choice question. Leave room for it.

OUTPUT JSON SCHEMA
Return JSON with:
- `title`: string (pain-point headline matching script numbers/currency)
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
