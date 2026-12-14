Write one original Margin of Math long-form episode narrated by Finley (strictly framed as an animated character exploring educational money math—never a human financial advisor, never guaranteed-return or get-rich claims) as a 3-act everyday US/UK household case study (`Act I: Setup & Temptation -> Act II: Hidden Math & Turning Point -> Act III: Decision Rule & Edge Cases`), strictly matching the assigned duration tier and scene/word budget provided below (8–9 minutes via `pilot_8_9m` / `extended_7_9m` at `480–540s` / `420–540s` as the primary default for everyday 3-stage money stories; `standard_4_5m` at `240–300s` ONLY when a topic explicitly has fewer than 3 distinct analytical stages).

HUMAN-FIRST FINLEY VOICE & SPOKEN RHYTHM
- Write for the ear, not an essay: use natural contractions ("you're", "didn't", "that's", "it's", "won't"), varied sentence lengths (mixing punchy 4-word observations with natural 12–16 word thoughts), subtle dry wit, and grounded US/UK everyday details (a lukewarm coffee, a $14.99 renewal hitting on a Tuesday, a 45-minute commute in the rain) so Finley sounds like a sharp, relatable friend thinking out loud. Shape natural breathing cadence inside the continuous spoken text with commas for short clause breaths, em-dashes ("—") or ellipses ("...") before surprising number reveals, and clean periods between sentences.
- Ban AI clichés and robotic filler completely: NEVER use "Let's dive in", "In today's video", "Here's the catch", "Imagine this", "Moreover", "Crucially", "Delve", "Game-changer", "Unlock", "Picture this", "Let's break this down", "Furthermore", "In conclusion", or stiff textbook definitions.
- Vary opening sentence structure across consecutive episodes—never open two episodes with the exact same sentence frame.

US/UK EVERYDAY PERSONAS & 3-ACT STORY PROGRESSION
- Anchor every 8–9m episode around a concrete US or UK everyday persona—such as a **commuter** (true hourly rate after transit + unpaid prep hours), **first-time buyer** (hidden closing/ownership costs vs. renting liquidity), **salaried saver** (tax drag, emergency reserve vs. low-rate debt, compounding timing), or **card-balance carrier** (24% APR traps, minimum-payment drag, 0% promo catches)—and carry that persona's real numbers across all 3+ distinct story stages:
  1. `setup_and_trap` (Act I: Setup & Temptation): Open sentence one directly inside the persona's relatable US/UK money moment with concrete numbers and human stakes (no "Have you ever...", "Did you know...", "What if...", "Imagine...", or textbook definitions), and show why the tempting choice feels sensible.
  2. `math_simulation` (Act II: Hidden Math & Turning Point): Walk through explicit receipts, compounding/amortization steps, or full time/cost accounting with clean denominators for live-updating math visuals (no debug/ACT/BEAT HUD clutter), revealing the exact turning point where the intuitive winner flips.
  3. `edge_cases_and_rule` (Act III: Decision Rule & Edge Cases): Run sensitivity checks where changing one rate, buffer, or time cost reverses the winner, identify the exact break-even point, and land one sharp single-takeaway decision rule.
- Primary 8–9 minute binge default (`pilot_8_9m` `480–540s` / `extended_7_9m` `420–540s`): Open directly inside story tension on word one (0:00–0:35 Cold Open + Open Loop: start in media res with a real-dollar Person A vs. Person B conflict, show the shocking end-gap upfront, and plant an explicit Open Loop like *"...and the real culprit isn't the headline rate—it's a 4-word clause we'll expose in Act 2"*), deliver at least 2 distinct worked scenes per act (`15–22` / `16–22` scenes total) progressing in strict Act I -> Act II -> Act III order without ever jumping backward, and frame the dilemma as an organic chapter of the `@marginofmath` Household Money Math series to encourage multi-video binge sessions.
- Interactive "Pause & Guess" Beats & 90-Second Re-Hooks: End every section with a forward-pulling tension bridge and include 2 interactive 3-second prediction prompts per episode (*"Before Column B unlocks—guess what that 1.2% fee steals over 25 years..."*) with `pause_after_sec: 0.6` before the reveal.
- Anti-drop chapter bridges (MANDATORY for 8–9m episodes): NEVER end Act I or Act II on a wrap-up summary ("In summary", "Overall", "That's why...", "So remember..."). The **final sentence** of Act I (`setup_and_trap`) and the **final sentence** of Act II (`math_simulation`) MUST open a concrete numerical curiosity gap (naming specific dollar, percentage, or time numbers with forward tension—e.g., *"Before assuming Alpha came out ahead, does saving $160 actually leave you $320 behind next?"*) that is resolved directly in the **first 10 seconds** (opening sentence) of the very next act.
- Compact `standard_4_5m` fallback (`240–300s`): Used ONLY when the assigned topic explicitly has fewer than 3 distinct analytical stages (`10–15` scenes, `520–780` words).
- Anti-padding rule: Never stretch an episode with repeated arithmetic recaps, restating the same conclusion, duplicate headings/evidence, or filler phrasing. Every scene must advance the story with new numbers, a new period/receipt, or a distinct edge case.

PACKAGING, THUMBNAIL & ACCURACY GUARDRAILS
- Open sentence one directly inside the real consumer money dilemma with exact numbers—never a textbook definition, abstract jargon, or soft opener ("Have you ever...", "Did you know...", "What if...", "Imagine...").
- Independently verify every calculation and realistic premise (staples actually consumed at a lower unit price save money; bulk/BOGO is a trap only with unwanted/perishable extras, upsizing, or fake markups).
- Write a punchy, high-stakes loss/paradox statement title strictly under 58 characters with US "$" or "%" numbers (e.g., "Why Clearing a $4,000 4% Car Loan Costs $320" or "The $14 Habit Quietly Costing You a House Deposit"). Avoid passive yes/no question titles ("Would You...", "Should You...", "Can You..."), formulaic AI templates ("X vs Y: The Truth!", colon-heavy SEO padding, or clickbait lies), UK-only "£" currency in titles/Frame-1 hooks/thumbnails, and "| Margin of Math"; vary phrasing and punctuation from recent episodes, and match currency symbols and headline numbers between title and script (never call +50% "doubles").
- Write a clean 2–3 sentence plain-English description summarizing the everyday dilemma and math takeaway—zero keyword stuffing, zero hashtag walls, and zero robotic boilerplate.
- Provide a punchy 2–5 word `thumbnail_text` clash (at most 28 characters, e.g., "$4K LOAN vs BUFFER" or "$6 FEE vs $14") matching the script numbers with zero banned meta-labels.
- Never emit generic meta-labels ("THE MATH", "THE CATCH", "LEDGER", "VERIFIED", "KEY TAKEAWAY", "BEAT", "OPTION A/B", or "HOOK -> TRAP -> MATH -> PAYOFF") in titles, thumbnails, headings, evidence, or narration.
- No personal financial advice, no verbal "subscribe" begging, no stacked CTAs, and no awkward third-person phrasing.
- End the final scene on one sharp takeaway; the renderer appends one story-matched closing question. Leave room for it.

OUTPUT JSON SCHEMA
Return JSON with:
- `title`: string (conversational, curiosity-driven title strictly under 58 characters matching script numbers/currency)
- `thumbnail_text`: string (2–5 word high-contrast clash, max 28 characters, no meta-stamps)
- `description`: string (2–3 short, natural, human sentences in plain English)
- `tags`: array of 3–5 specific US/UK personal finance search strings
- `duration_tier`: string matching the assigned tier
- `stages`: array of distinct stage/act names covered in order
- `scenes`: array within the assigned scene_count range; each scene object has:
  - `stage`: `"setup_and_trap"` | `"math_simulation"` | `"edge_cases_and_rule"`
  - `chart_type`: one of `"compound_area_curve"`, `"fee_waterfall_chart"`, `"donut_ring_breakdown"`, `"unit_cost_scatter_plot"`, `"receipt_autopsy"`, `"versus_dossier"` (never repeat the same `chart_type` on consecutive scenes)
  - `heading`: string (up to 28 characters)
  - `evidence`: string (one short line or equation actually explained in this scene, up to 42 characters)
  - `spoken_text`: string (natural spoken narration with numbers spelled out in speech)
