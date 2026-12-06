# @marginofmath Brand & Motion Design System (Option A — Pure Editorial Magazine)

Canonical visual, motion, and character specification for **Margin of Math** (`@marginofmath`) Shorts (`1080x1920 @ 30fps` full-bleed) and Landscape Episodes (`1920x1080 @ 24fps`).

---

## 1. Option A Palette & Surface-Adaptive Contrast
- **Warm Editorial Ivory (Canvas):** `#FAF9F5`
- **Soft Editorial Card Surface:** `#F0EEE6` (hairline border: `1px solid #D5CFC0`, subtle paper shadows `#EAE5D9` / `#DDD7C9`)
- **Primary Ink:** `#1F1E1D`
- **Muted Editorial Ink:** `#6A655E`
- **Terracotta (Primary Accent / Higher Cost):** `#D97757` (`#B85334` on light cards)
- **Calm Teal (Positive Comparison / Gain):** `#2A8C82` (`#1F6E66` on light cards, `#47B5A9` on dark plates)
- **Warm Gold (Active Caption Highlight & On-Dark Figures):** `#E0A938` (`#9E680C` on light cards)

Surface-adaptive contrast rules:
- **On light `#FAF9F5` / `#F0EEE6` cards:** Use `#1F1E1D` primary text, `#6A655E` labels, `#9E680C` or `#1F1E1D` numbers, `#1F6E66` teal, and `#B85334` terracotta accents.
- **On dark `#1F1E1D` caption/callout plates:** Use `#FAF9F5` primary text, `#E0A938` active highlights/figures, and `#47B5A9` teal accents.

---

## 2. Typography, Channel Mark & Safe Zones
- **Headlines & Hooks (3–6 words):** Classic editorial serif (`PlayfairDisplay` / `Newsreader` / `Georgia Bold`) with a thin `1px` hairline divider—no thick pill borders or stacked sub-pills.
- **Labels, Body & Captions:** Clean editorial sans-serif (`Montserrat` / `Poppins` / `Lato` / `Segoe UI`) with uppercase tracked (`+5%`) kickers.
- **Tabular Lining Figures (`tnum`):** Fixed-advance digit rendering on all numbers, prices, percentages, and live-ticking counters so digits never jitter.
- **Channel Mark:** Keep `@MARGINOFMATH` subtle and understated (`#6A655E` tracked sans + `1px` hairline rule)—never inside a heavy top banner pill.
- **Shorts Full-Bleed `1080x1920` Safe Zone:**
  - `x_min: 80`, `x_max: 900`, `y_min: 220`, `caption_y: 1365`, zero blurred/letterboxed sidebars.
  - **Finley Left-to-Center Continuity:** Keep Finley in the lower-left safe zone (`x <= 400`, `feet_bot <= stage_bot`) during explanation/comparison beats so right-column cards (`x: 420..900`) and live counters/curves stay unobstructed. For the `outro`, smoothly glide Finley to horizontal center over `0.4s–0.6s` using cosine ease-in-out (`ease_in_out_cosine`) while fading out any outgoing comparison card—never snapping/teleporting instantaneously, with zero text over Finley's head.
  - **Bottom Captions:** Stable `2–3` word chunks in the lower safe zone with `#E0A938` active-word highlight (no single-word pop-in flicker).

---

## 3. Meta-Clutter Ban & Motion Craft
- **Strictly Banned Meta-Clutter:** Never render `"LEDGER"`, `"VERIFIED"`, `"THE MATH"`, `"THE CATCH"`, `"HOOK -> TRAP -> MATH -> PAYOFF"` (or any internal script-stage progress bar), circular progress rings, heavy background graph grids, blank placeholder boxes, or stacked sub-pills beneath top headers.
- **Primary Motion Curve:** Smooth `cubic-bezier(0.22, 1, 0.36, 1)` entrances, ShotCraft-style paper wipes/deck deals, librosa-timed rhythm ticks, optional transparent Manim curves, and clean non-verbal endings (no verbal subscribe outro or stacked double CTAs).
- **Unified Character & World:** Keep Finley and Warm Editorial Ivory continuous from `0:00` through the outro.
