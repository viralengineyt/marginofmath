# Script & Packaging Operational Rules

These rules apply across both 9:16 Shorts (`engine/agents/script_agent.py`, `engine/agents/critic_agent.py`) and 16:9 weekly episodes (`engine/weekly_episode.py`), plus metadata packaging (`engine/agents/uploader_agent.py`).

## 1. Sentence-One Hook & High-Stakes Trade-Off
- Lead directly on word 1 with a concrete financial contradiction, dollar stake, or rate/percentage clash on everyday consumer money choices (debt vs. cash buffer, checkout/takeout/shipping fees, subscriptions, grocery unit prices, lifestyle vs. compounding).
- Create a sharp "what happens next?" curiosity gap immediately within 0.0–2.0s.
- Never open with textbook definitions, abstract jargon, or soft question openers ("Have you ever...", "Did you know...", "What if...", "Imagine...").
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
- Drop verbal "subscribe" / "like and subscribe" / "follow for more" outros and third-person phrasing (e.g., "Share this with a friend who... so they...").
- For 9:16 Shorts, target a focused 45–55s everyday US/UK story arc (`105–132` words when not in a short-setup retention trial) with a human stake, turning point, and crisp `"Margin Rule"` payoff rather than a passive question, and pair each Short upload with a relevant companion explainer from `memory/longform.json` plus varied US/UK search/browse tags and descriptions.
- For 16:9 weekly episodes, structure every script as a 3-act case study (`Act I: Setup & Temptation -> Act II: Hidden Math & Turning Point -> Act III: Decision Rule & Edge Cases`) with chapter timestamps and a `1280x720` contrast thumbnail (`<= 28` chars), defaulting to the 8–9 minute tier (`pilot_8_9m` / `extended_7_9m`, `420–540s`) for everyday 3-stage money stories and falling back to `standard_4_5m` (`240–300s`) only when a topic explicitly has fewer than 3 distinct analytical stages, ending on one clean takeaway followed by one closing binary-choice question without stacked CTAs.
- Pre-Feb 1 YPP readiness: maintain non-repetitive originality across scenarios, numbers, titles, and tags; track qualified public long-form watch hours toward 4,000 (excluding Shorts Feed watch time); and confirm 2-Step Verification is enabled in YouTube Studio's Earn tab.
