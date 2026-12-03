# @marginofmath Brand & Motion Design System

Canonical visual, motion, and character specification for **Margin of Math** (`@marginofmath`) Shorts (`1080x1920 @ 30fps`) and Landscape Episodes (`1920x1080 @ 24fps`).

---

## 1. Color & Surface-Adaptive Contrast
- **Deep Slate (Primary Canvas / Dark Surface):** `#16202A`
- **Elevated Slate Plate:** `#1D2A36` (border: `1.5px solid #2D3E4E`)
- **Warm Ivory / Parchment (Light Surface / On-Dark Body Text):** `#F4F1EA` (border: `1.5px solid #D6CFC2`)
- **Soft Gold (On-Dark Key Numbers & Headers):** `#E0A938`
- **High-Contrast Gold-Amber (On-Light Numbers & Callouts):** `#B87D14`
- **Calm Teal (On-Dark Comparisons & Highlights):** `#2A8C82` (bright teal highlight `#47B5A9` when needed for small text)
- **Deep Teal (On-Light Teal Accents):** `#1F6E66`

Surface-adaptive contrast rules:
- **On dark `#16202A` / `#1D2A36` surfaces:** Use `#F4F1EA` body text, `#E0A938` headers/numbers, and `#2A8C82` comparison bars/accents.
- **On light `#F4F1EA` parchment/receipt surfaces:** Use `#16202A` primary text, `#16202A` or `#B87D14` for numbers, and `#1F6E66` for teal accents. Never place low-contrast gold or ivory text on light backgrounds.

---

## 2. Typography & Safe Zones
- **Display & Body Sans:** Clean geometric sans-serif (`Montserrat` / `Poppins` / `Lato`, falling back cleanly to local system sans-serifs).
- **Headers & Category Labels:** Uppercase, wide-tracked (`+4%` to `+6%` letter-spacing) SemiBold/Bold.
- **Prices & Math:** Crisp tabular-aligned figures (`tabular-nums` / fixed-advance digit alignment) so numbers never shift horizontally.
- **Shorts Safe Zone (`1080x1920`):**
  - `x_min: 80`, `x_max: 900` (leaves right-edge clearance for YouTube Shorts UI icons)
  - `y_min: 280` (top clearance)
  - `caption_y: 1320` (centered inside mobile safe zone, balanced vertical spacing without top crowding or bottom void)
  - Stacked pills/tags must maintain at least `24–36 px` vertical gap.
- **Landscape Safe Zone (`1920x1080`):**
  - `80 px` outer margin (`x: 80..1840`, `y: 72..1008`), lower-third captions centered cleanly on layered editorial plates without overlapping Finley or proof cards.

---

## 3. Editorial Card Craft, Motion & Story Beats
- **Layered Editorial Plates:** Style cards, receipts, and captions with soft drop shadows, crisp borders, warm parchment (`#F4F1EA`) or deep slate (`#1D2A36`) surfaces, and clean bar/metric callouts — never flat boxes or blue-underlined single words.
- **Unified Character & World:** Keep one unified Finley character and visual world from `0:00` through the outro (never switch to a different illustrated face on the outro).
- **Primary Motion Curve:** Smooth position/scale eases (`cubic-bezier(0.22, 1, 0.36, 1)`) with zero static wobble.
- **Story Beats (Shorts):** Vary framing and props smoothly across beats: hook (`0:00`), trap/catch (`0:05`), math breakdown (`0:11`), and takeaway + natural closing share line (`0:22+`).
- **Standard Durations:**
  - Pose / rig state transition: `0.34s`
  - Proof card / receipt row reveal: `0.24s–0.30s`
  - Outro crossfade: `0.36s`
