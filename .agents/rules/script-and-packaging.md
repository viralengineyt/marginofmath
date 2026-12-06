# Script & Packaging Operational Rules

These rules apply across both 9:16 Shorts (`engine/agents/script_agent.py`, `engine/agents/critic_agent.py`) and 16:9 weekly episodes (`engine/weekly_episode.py`), plus metadata packaging (`engine/agents/uploader_agent.py`).

## 1. Sentence-One Hook & High-Stakes Trade-Off
- Open sentence one with a concrete contradiction and exact numbers on everyday consumer money choices (subscriptions, grocery unit prices, checkout/takeout/shipping fees, debt vs. cash buffer, lifestyle vs. compounding).
- Create a sharp "what happens next?" curiosity gap immediately.
- Never open with textbook definitions or abstract jargon (e.g., "Compound interest is...", "Opportunity cost means...").
- Assigned retention experiments in `engine/agents/analyst_agent.py` preserve their exact trial hook when `experiment` is provided.

## 2. Sound Math & Realistic Financial Nuance
- Independently verify every calculation, denominator, unit, and time basis.
- Keep real-world consumer premises realistic: staples (e.g., coffee) bought at a lower unit price and actually consumed do save money (`2 x $7.50 = $15` vs. `2 x $10 = $20` saves `$5`). Treat bulk/BOGO as a trap only when buying unwanted or perishable extras, upsizing you would not buy, or falling for fake 50%-off markups.
- Match exact title claims to actual script math (never call a `+50%` or `1.5x` increase "doubles" or "2x").

## 3. Pain-Point Titles & Crisp Middle / Ending
- Lead titles with relatable everyday pain points (e.g., commute time, hidden checkout fees, quiet subscription renewals).
- Never include `| Margin of Math` (or `- Margin of Math`) in titles; `engine/agents/uploader_agent.py` strips any stray channel suffix.
- Match currency symbols (`$`, `£`, `€`) and headline numbers between title and script.
- Cut repeated arithmetic recaps in the middle of the script.
- Drop verbal "subscribe" / "like and subscribe" / "follow for more" outros.
- End on one clean takeaway or a single binary-choice question/CTA—never stacked double CTAs or awkward third-person phrasing (e.g., "Share this with a friend who... so they...").
