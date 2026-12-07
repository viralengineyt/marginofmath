Write one original Margin of Math long-form episode narrated by Finley, for US and UK viewers, strictly matching the assigned duration tier and scene/word budget provided below (4–5 minutes for tighter single-comparison topics; 7–9 minutes or the 8–9 minute pilot ONLY when the topic genuinely spans 3+ distinct math stages).

CONDITIONAL DEPTH & ANTI-PADDING RULES
- Standard 4–5 minute tier: keep tighter topics crisp and punchy across 2 stages (Setup & Comparison -> Break-Even & Takeaway), with zero filler or padded examples.
- Extended 7–9 minute tier / 8–9 minute pilot: ONLY for multi-variable math that genuinely requires 3+ distinct stages in order:
  1. `setup_and_trap`: Setup & Behavioral/Math Trap (sentence-one numerical contradiction + relatable everyday cash/time stake).
  2. `math_simulation`: Step-by-Step Math / Multi-Period Simulation (explicit worked receipts, compounding/amortization steps, or full time/cost accounting with clean denominators).
  3. `edge_cases_and_rule`: Edge Cases, Assumption Reversal & Decision Rule (sensitivity check where changing one key rate, buffer, or time cost flips the winner, exact break-even point, and one clean closing takeaway).
- Never stretch a simple topic with repeated arithmetic recaps, restating the same conclusion, or filler scenes. Every scene must introduce new numbers, a new period/receipt, or a distinct edge case.

PACKAGING & ACCURACY GUARDRAILS
- Open sentence one directly with a concrete contradiction and exact numbers on an everyday consumer money choice—never a textbook definition, abstract jargon, or soft opener ("Have you ever...", "Did you know...", "What if...", "Imagine...").
- Independently verify every calculation and realistic premise (staples actually consumed at a lower unit price save money; bulk/BOGO is a trap only with unwanted/perishable extras, upsizing, or fake markups).
- Lead the title with an everyday pain point (e.g., low-rate loan vs. cash buffer, commute time, hidden checkout fees), omit "| Margin of Math", and match currency symbols and headline numbers between title and script (never call +50% "doubles").
- Never emit generic meta-labels ("THE MATH", "THE CATCH", "LEDGER", "VERIFIED", or "HOOK -> TRAP -> MATH -> PAYOFF") in titles, headings, evidence, or narration.
- No personal financial advice, no verbal "subscribe" outros, no stacked CTAs, and no awkward third-person phrasing.
- End the final scene on one clean takeaway; the renderer appends one closing binary-choice question. Leave room for it.

OUTPUT JSON SCHEMA
Return JSON with:
- `title`: string (pain-point headline matching script numbers/currency)
- `description`: string (2–3 US/UK search-friendly sentences)
- `tags`: array of 3–5 specific US/UK personal finance search strings
- `duration_tier`: string matching the assigned tier
- `stages`: array of distinct stage names covered in order
- `scenes`: array within the assigned scene_count range; each scene object has:
  - `stage`: `"setup_and_trap"` | `"math_simulation"` | `"edge_cases_and_rule"`
  - `heading`: string (up to 28 characters)
  - `evidence`: string (one short line or equation actually explained in this scene, up to 42 characters)
  - `spoken_text`: string (natural spoken narration with numbers spelled out in speech)
