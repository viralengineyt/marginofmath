import json
import math
import os
from pathlib import Path
import re

from engine.agents.script_packaging_rules import (
    _BANK_AND_COUNTRY_RULE_RE,
    _AI_RE,
    classify_opening_structure,
    classify_title_pattern,
    strip_banned_meta_labels,
    validate_human_voice,
    validate_opening_variety,
    validate_spoken_cadence,
    validate_title_variety,
    validate_no_unsourced_statistics,
    validate_universal_money_math_purity,
    validate_us_or_neutral_currency,
)
from engine.agents.strategy_store import (
    HOOK_PATTERNS,
    VISUAL_RECIPES,
    format_learned_rules_prompt,
    get_active_outlier_packaging_lock,
    infer_hook_pattern,
    infer_topic_pillar,
    infer_visual_recipe,
    load_strategy_weights,
    weighted_choice_from_weights,
)
from engine.agents.planner_agent import format_video_brief
from engine.agents import two_paths
from engine.agents.topic_agent import load_retention_context
from engine.agents.uploader_agent import DEFAULT_LONGFORM_PATH, select_companion_explainer
from engine.llm_client import generate_json
from engine.renderer.charts import CHART_TYPES, infer_chart_spec
from engine.renderer.closing import bridge_margin_rule_to_hook, closing_line, ensure_margin_rule_colon


def validate_short_ai_slop_and_purity(script_data: dict) -> str:
    """Reject robotic AI-slop phrases and bank/country-specific tax rules across Short script fields."""
    if not isinstance(script_data, dict):
        return 'Script must be a JSON object.'
    parts = [
        str(script_data.get('title') or ''),
        str(script_data.get('description') or ''),
        str(script_data.get('margin_rule') or ''),
    ]
    for b in (script_data.get('beats') or []):
        if isinstance(b, dict):
            parts.append(str(b.get('spoken_text') or ''))
            parts.append(str(b.get('badge_text') or ''))
    full_blob = ' '.join(p for p in parts if p)
    return (
        validate_human_voice(full_blob)
        or validate_universal_money_math_purity(full_blob)
        or validate_no_unsourced_statistics(full_blob)
    )


_TAX_RETIREMENT_REPLACEMENTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r'\b401\s*\(?k\)?\b', re.I), 'retirement account'),
    (re.compile(r'\b(?:roth|traditional|sep|simple)\s+ira\b', re.I), 'tax-advantaged account'),
    (re.compile(r'\b(?:stocks?\s+(?:and|&)\s+shares\s+|lifetime\s+|cash\s+|junior\s+)?(?:isa|lisa)\b', re.I), 'investment account'),
    (re.compile(r'\b(?:hsa|529\s+plan)\b', re.I), 'savings account'),
    (re.compile(r'\b(?:irs|hmrc|fdic|fscs|ecb)\b', re.I), 'financial regulators'),
    (re.compile(r'\b(?:social\s+security|national\s+insurance|medicare|nhs|state\s+pension)\b', re.I), 'public benefits'),
    (re.compile(r'\b(?:help\s+to\s+buy|stamp\s+duty|council\s+tax|capital\s+gains\s+tax|inheritance\s+tax|federal\s+tax|tax\s+bracket)\b', re.I), 'tax costs'),
    (re.compile(r'\b(?:ppf|epf|epfo|nps|elss|rrsp|tfsa|resp|superannuation|kiwisaver|cpf|mpf)\b', re.I), 'retirement account'),
    (re.compile(r'\b(?:tds|itr|gst)\b', re.I), 'tax'),
    (re.compile(r'\b(?:section|sec\.?|u\/s)\s*\d{2,3}[a-z]{0,3}\b', re.I), 'tax rules'),
    (re.compile(r'\b80\s*(?:c|ccd|d|e|g|tta|ttb)\b', re.I), 'tax rules'),
    (re.compile(r'\b(?:income\s+tax\s+act|old\s+tax\s+regime|new\s+tax\s+regime|tax\s+code|tax\s+section)\b', re.I), 'tax rules'),
    (re.compile(r'\b(?:cra|ato|rbi|sebi|irdai|pfrda|npci|reserve\s+bank(?:\s+of\s+\w+)?|securities\s+and\s+exchange\s+commission|finra|cfpb|fca|asic|osfi|bank\s+of\s+canada|bank\s+of\s+japan|people\'s\s+bank\s+of\s+china)\b', re.I), 'financial regulators'),
    (re.compile(r'\b(?:sbi|state\s+bank\s+of\s+india|hdfc|icici|axis\s+bank|kotak|yes\s+bank|pnb|punjab\s+national\s+bank|bank\s+of\s+baroda|canara\s+bank|union\s+bank|indusind|idfc|bajaj\s+finance|paytm|phonepe|zerodha|groww|upstox|lic|td\s+bank|rbc|royal\s+bank|scotiabank|bmo|cibc|commonwealth\s+bank|westpac|anz\s+bank|national\s+australia\s+bank|dbs|ocbc|uob|standard\s+chartered|deutsche\s+bank|bnp\s+paribas|ubs|credit\s+suisse|ing\s+bank|morgan\s+stanley|discover\s+bank|ally\s+bank|sofi|paypal|klarna|afterpay)\b', re.I), 'a major lender'),
    (re.compile(r'\b(?:federal\s+reserve|bank\s+of\s+england|bank\s+of\s+america|chase\s+bank|jpmorgan|jp\s+morgan|wells\s+fargo|citibank|citi\s+bank|capital\s+one|goldman\s+sachs|barclays|hsbc|lloyds|natwest|santander|monzo|revolut|charles\s+schwab|fidelity|vanguard|robinhood|american\s+express|amex)\b', re.I), 'a major lender'),
)
_DANGLING_TAIL_WORD_RE = re.compile(
    r'(?:[,;:\s—–-]+)?\b(?:because|and|so|which|that|with|to|for|or|but)\s*[,;:\s—–-]*$',
    re.IGNORECASE,
)


def sanitize_universal_money_math_text(text: str) -> str:
    """Strip banned AI filler phrases, bank names, and country-specific tax rules."""
    cleaned = strip_banned_meta_labels(str(text or ''))
    cleaned = _AI_RE.sub('', cleaned)
    for pat, repl in _TAX_RETIREMENT_REPLACEMENTS:
        cleaned = pat.sub(repl, cleaned)
    if _BANK_AND_COUNTRY_RULE_RE.search(cleaned):
        cleaned = _BANK_AND_COUNTRY_RULE_RE.sub('your account', cleaned)
    cleaned = re.sub(r'\s+([,.;!?])', r'\1', cleaned)
    cleaned = re.sub(r'([.!?]\s*)([,;:])\s*', r'\1', cleaned)
    cleaned = re.sub(r'\s{2,}', ' ', cleaned).strip(' ,;:-')
    return cleaned


_STOCK_SENTENCE_RE = re.compile(
    r"^(?:here\x27s\s+the\s+(?:honest\s+|real\s+)?(?:comparison|math|thing|deal|breakdown)|"
    r"let\x27s\s+(?:do\s+the\s+math|run\s+the\s+numbers|break\s+it\s+down)|"
    r"(?:and\s+)?here\x27s\s+where\s+it\s+gets\s+interesting|the\s+math\s+is\s+simple|"
    r"the\s+margin\s+rule\s+is\s+simple)[.!:]?$",
    re.IGNORECASE,
)
_ATMOSPHERE_RE = re.compile(
    r"\b(?:rain|drizzle|thunder|snow|storm|dimly\s+lit|flickering|neon|the\s+fridge\s+hums|sunlight)\b",
    re.IGNORECASE,
)
_SLOP_WORD_FIXES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r'\b(?:quietly|silently|sneakily)\s+', re.I), ''),
    (re.compile(r'\bsneaky\s+', re.I), ''),
    (re.compile(r'\s*,?\s*hiding\s+in\s+plain\s+sight', re.I), ''),
    (re.compile(r'(^|(?<=[.!?]\s))wait\s*(?:—|–|-|,|\.\.\.)\s*', re.I), r'\1'),
)


def humanize_spoken_text(text: str) -> str:
    """Remove the habits that make narration sound machine-written, without touching any number.

    Drops stock lead-in sentences ("Here's the honest comparison."), weather/atmosphere scene-setting
    that carries no money fact ("Rain hits the window while..."), and filler words like "quietly" and
    "sneaky". A beat never loses its last sentence.
    """
    cleaned = re.sub(r'\s+', ' ', str(text or '')).strip()
    if not cleaned:
        return cleaned
    for pat, repl in _SLOP_WORD_FIXES:
        cleaned = pat.sub(repl, cleaned)
    sentences = re.split(r'(?<=[.!?])\s+(?=["“]?[A-Z$])', cleaned)
    kept = []
    for sent in sentences:
        bare = sent.strip()
        if _STOCK_SENTENCE_RE.match(bare):
            continue
        if _ATMOSPHERE_RE.search(bare) and not re.search(r'[$%\d]', bare):
            continue
        kept.append(bare[:1].upper() + bare[1:] if bare else bare)
    if not kept:
        return cleaned
    return re.sub(r'\s{2,}', ' ', ' '.join(kept)).strip()


def clean_dangling_loop_bridge(text: str, hook_text: str = '') -> str:
    """Trim/rewrite trailing conjunctions, prepositions, or open commas on the final beat's closing text."""
    del hook_text
    cleaned = re.sub(r'\s+', ' ', str(text or '')).strip()
    if not cleaned:
        return 'Compare the full receipt before your next trade-off.'
    # Iteratively strip trailing dangling words or hanging commas/dashes.
    while cleaned and (_DANGLING_TAIL_WORD_RE.search(cleaned) or cleaned.endswith((',', ';', ':', '—', '–', '-'))):
        nxt = _DANGLING_TAIL_WORD_RE.sub('', cleaned).rstrip(' ,;:—–-')
        if nxt == cleaned:
            nxt = cleaned.rstrip(' ,;:—–-')
        cleaned = nxt
        if not cleaned:
            break
    if not cleaned:
        return 'Compare the full receipt before your next trade-off.'
    if cleaned[-1] not in '.!?':
        cleaned += '.'
    return cleaned


def repair_short_script(
    script_data: dict,
    theme_cfg: dict | None = None,
    *,
    experiment: dict | None = None,
) -> dict:
    """Deterministically repair AI filler, bank/country terms, dangling loop bridges, and packaging before TTS/render."""
    if not isinstance(script_data, dict):
        return {}
    repaired = json.loads(json.dumps(script_data))
    if isinstance(repaired.get('title'), str):
        title_clean = sanitize_universal_money_math_text(repaired['title'])
        title_clean = re.sub(r'\s*\|\s*Margin\s+of\s+Math.*$', '', title_clean, flags=re.I).strip()
        if len(title_clean) > 58:
            title_clean = title_clean[:58].rsplit(' ', 1)[0].strip() or title_clean[:58]
        repaired['title'] = title_clean or 'The Hidden Cost Behind Everyday Money Choices'
    else:
        repaired['title'] = 'The Hidden Cost Behind Everyday Money Choices'

    if isinstance(repaired.get('description'), str) and repaired['description'].strip():
        repaired['description'] = sanitize_universal_money_math_text(repaired['description'])[:490]
    else:
        repaired['description'] = 'A quick everyday money math breakdown comparing sticker prices against real out-of-pocket totals.'

    if not isinstance(repaired.get('tags'), list) or len(repaired['tags']) < 3:
        repaired['tags'] = ['personal finance', 'money math', 'everyday spending']

    beats = repaired.get('beats')
    if isinstance(beats, list):
        for idx, b in enumerate(beats):
            if not isinstance(b, dict):
                continue
            if b.get('story_role') == 'pause':
                b['spoken_text'] = ''
                b['badge_text'] = ''
                continue
            if isinstance(b.get('spoken_text'), str):
                b['spoken_text'] = humanize_spoken_text(sanitize_universal_money_math_text(b['spoken_text']))
            if isinstance(b.get('badge_text'), str):
                b['badge_text'] = sanitize_universal_money_math_text(b['badge_text'])[:34]
            chart = b.get('chart')
            if isinstance(chart, dict):
                if isinstance(chart.get('title'), str):
                    chart['title'] = sanitize_universal_money_math_text(chart['title'])[:22]
                for row in chart.get('rows') or []:
                    if isinstance(row, dict):
                        if isinstance(row.get('label'), str):
                            row['label'] = sanitize_universal_money_math_text(row['label'])[:15]
                        if isinstance(row.get('value'), str):
                            row['value'] = sanitize_universal_money_math_text(row['value'])[:12]

        if beats and isinstance(beats[-1], dict) and beats[-1].get('story_role') != 'pause':
            hook_spoken = str(beats[0].get('spoken_text') or '') if isinstance(beats[0], dict) else ''
            beats[-1]['spoken_text'] = clean_dangling_loop_bridge(
                str(beats[-1].get('spoken_text') or ''),
                hook_text=hook_spoken,
            )

        hook_spoken = str(beats[0].get('spoken_text') or '') if (beats and isinstance(beats[0], dict)) else ''
        raw_mr = str(repaired.get('margin_rule') or '').strip()
        if raw_mr:
            mr_clean = sanitize_universal_money_math_text(raw_mr)
            # Strip bare dangling prepositions/commas if they aren't a deliberate bridge phrase.
            if re.search(r'(?:,\s*$|\b(?:and|with|to|for|or|but|that)\s*$)', mr_clean, re.I) and not re.search(
                r'\b(?:whether\s+to|explains?\s+why|because)\s*$', mr_clean, re.I
            ):
                mr_clean = _DANGLING_TAIL_WORD_RE.sub('', mr_clean).rstrip(' ,;:—–-')
            if not mr_clean.casefold().startswith('margin rule'):
                mr_clean = f'Margin Rule: {mr_clean}'
            mr_clean = ensure_margin_rule_colon(mr_clean)
            repaired['margin_rule'] = bridge_margin_rule_to_hook(mr_clean, hook_spoken) or mr_clean
        elif not experiment:
            full_spoken = ' '.join(str(b.get('spoken_text') or '') for b in beats if isinstance(b, dict))
            repaired['margin_rule'] = closing_line(
                (theme_cfg or {}).get('outro', {}),
                full_spoken,
                video_format='short',
                script_data=repaired,
            )
    return repaired


def generate_pinned_math_challenge(script_data: dict, topic: dict | None = None) -> str:
    """Generate one crisp binary-choice math puzzle for the pinned comment to boost retention dwell time."""
    existing = str((script_data or {}).get('pinned_math_challenge') or '').strip()
    if existing and '?' in existing:
        return existing
    title = str((script_data or {}).get('title') or (topic or {}).get('title') or '').strip()
    pillar = str((script_data or {}).get('topic_pillar') or (topic or {}).get('topic_pillar') or 'behavioral_trap')
    if pillar == 'compounding' or '25' in title or '35' in title:
        return 'Quick math check: Starting $300/mo at age 25 vs. age 35 at 8%—is the age-25 lead closer to (A) $120k or (B) $380k by age 65?'
    if pillar == 'unit_price_math':
        return 'Quick math check: $6 for 12 oz vs. $9 for 20 oz—which lowers your cost per oz, (A) the $6 pack or (B) the $9 pack?'
    if pillar == 'hidden_fees':
        return 'Quick math check: A 1.5% annual fee on $100k over 25 years—does it cost closer to (A) $37,500 or (B) $185,000 in lost growth?'
    if pillar == 'savings_vs_investing':
        return 'Quick math check: $10,000 debt at 7% vs. $10,000 cash earning 4%—which side wins after 12 months, (A) paying the 7% debt or (B) holding 4% cash?'
    return 'Quick math check: Would you rather take (A) $500 guaranteed today or (B) a 50% shot at $1,200—and why?'


def write_script(
    theme_cfg: dict, models_cfg: dict, topic: dict, feedback: str | None = None, *,
    previous_script: dict | None = None, experiment: dict | None = None,
    story_mode: bool | None = None,
) -> dict:
    is_story_mode = (experiment is None) if story_mode is None else bool(story_mode and experiment is None)
    cfg = theme_cfg['script']
    prompt_md = Path(cfg['prompt_path']).read_text(encoding='utf-8')
    learned_rules_block = format_learned_rules_prompt(max_rules=10)
    agent_cfg = models_cfg['agents']['script']
    revision = f'\nRevision required: {feedback}' if feedback else ''
    if previous_script:
        revision += '\nRevise this draft and preserve the parts that already work: '
        revision += json.dumps(previous_script, ensure_ascii=False)
    trial = ''
    if experiment:
        trial = '\nApply this assigned retention experiment. Use its hook and badge verbatim. '
        trial += 'Use the specified opening scene, proof card rule and example inputs. ' + json.dumps(experiment, ensure_ascii=False)
    retention = topic.get('retention_guidance') or load_retention_context()
    strategy = load_strategy_weights().get('weights', {})
    target_hook = topic.get('target_hook_pattern') or weighted_choice_from_weights(
        list(HOOK_PATTERNS), strategy.get('hook_pattern', {})
    )
    target_recipe = topic.get('target_visual_recipe') or weighted_choice_from_weights(
        list(VISUAL_RECIPES), strategy.get('visual_recipe', {})
    )
    insights_note = ''
    if retention:
        insights_note = '\nRetention insights (sharpen hook, pacing, and story-matched ending): ' + json.dumps(retention, ensure_ascii=False)
    if not experiment:
        active_lock = get_active_outlier_packaging_lock()
        if active_lock and active_lock.get('title_formula'):
            insights_note += (
                f"\nOutlier Packaging Lock ACTIVE ({active_lock.get('remaining_episodes', 0)} eps left): "
                f"preserve winning title_formula={active_lock['title_formula']!r} while rotating a fresh behavioral money math scenario."
            )
        insights_note += (
            f'\nStrategy guidance: prefer hook_pattern={target_hook} '
            f'and visual_recipe={target_recipe} (include a 2-row revelation chart for comparison_cards, receipt_breakdown, or animated_curve).'
        )
        story_words = cfg.get('story_word_target') or cfg.get('story_word_count') or [65, 85]
        insights_note += (
            f'\nEveryday Story-Arc Short (30–40s): target {story_words[0]}–{story_words[1]} spoken words total '
            '(aim: hook 6–10w, escalation 16–24w, pause 0w, revelation 22–32w across its beats, payoff 8–14w; '
            'short sentences, at most one dollar figure per sentence, told to "you" with no invented named '
            'characters or weather scene-setting) '
            'putting the viewer inside a real universal life-stage dilemma (first salary after rent/commute, 0% APR car '
            'deal trap, daily habit vs. house deposit, or debt vs. cash buffer) with Frame-1 Mute Contrast & Cover '
            'Frame legibility (2–3 bold numbers/words + Finley reaction visible at 0.0s before audio registers). '
            'Structure the arc around EITHER exponential escalation rungs (1 yr -> 5 yr -> 10 yr -> 20 yr / '
            'progressive cost stakes, optionally listed in revelation chart.milestones) OR a chain-of-fixes '
            'consumer trade-off (habit -> hidden trap -> fix -> secondary catch -> sharp payoff). '
            'Verify every calculation matches across hook, escalation, revelation, and chart, keep Finley framed '
            'strictly as an animated educational character exploring money math (never a financial advisor), '
            'and end on a single-takeaway Margin Rule payoff.'
        )
        companion = select_companion_explainer(
            {'title': str(topic.get('title') or topic.get('idea') or ''), 'description': str(topic.get('scenario') or '')},
            theme_cfg,
            topic=topic,
            longform_path=DEFAULT_LONGFORM_PATH,
        )
        if companion:
            raw_companion_title = str(companion.get('title') or '').strip()
            insights_note += (
                f"\nCompanion explainer context (Short serves as a focused story beat feeding into): "
                f"{raw_companion_title!r} ({companion.get('duration_label', 'full')})."
            )
            topic['_companion_explainer_title'] = raw_companion_title
    if not experiment and (
        topic.get('blocked_hooks')
        or topic.get('blocked_titles')
        or topic.get('blocked_last_numbers')
        or topic.get('blocked_closings')
    ):
        last_open_struct = topic.get('blocked_opening_structure') or (
            classify_opening_structure(topic['blocked_hooks'][-1]) if topic.get('blocked_hooks') else ''
        )
        last_title_sig = (topic.get('blocked_title_pattern') or {}).get('signature') or (
            classify_title_pattern(topic['blocked_titles'][-1]).get('signature', '') if topic.get('blocked_titles') else ''
        )
        insights_note += (
            '\nAvoid repeating recent hooks: ' + json.dumps(topic.get('blocked_hooks', []), ensure_ascii=False)
            + ', recent titles: ' + json.dumps(topic.get('blocked_titles', []), ensure_ascii=False)
            + ', previous video numbers: ' + json.dumps(topic.get('blocked_last_numbers', []), ensure_ascii=False)
            + ', and recent closing lines: ' + json.dumps(topic.get('blocked_closings', []), ensure_ascii=False)
            + (f"\nOpening & title variety lock: do NOT start beat 0 with '{last_open_struct}' structure, and do NOT reuse title pattern '{last_title_sig}'." if (last_open_struct or last_title_sig) else '')
        )
    brief_text = format_video_brief(topic.get('video_brief') or {})
    if brief_text:
        insights_note += '\nVideo brief from the planner (follow it; it outranks general guidance above):\n' + brief_text
    wants_two_paths = experiment is None and topic.get('short_format') == two_paths.FORMAT_TWO_PATHS
    if wants_two_paths:
        insights_note += two_paths.prompt_block()
    prompt = (
        f'{prompt_md}'
        + (f'\nLearned Edit & Video QA Rules (apply strictly):\n{learned_rules_block}' if learned_rules_block else '')
        + f'\nTopic: {json.dumps({k: v for k, v in topic.items() if k != "video_brief"}, ensure_ascii=False)}{insights_note}{trial}{revision}\n'
        'VOICE & PACKAGING QUALITY (MANDATORY):\n'
        '- 0–3s CONTRADICTION + EXACT DOLLAR GAP COLD OPEN: Sentence 1 MUST open in media res with a counterintuitive '
        'real-dollar contradiction and exact numbers (e.g. "Paying off a $12,000 balance early can leave you $4,300 poorer."). '
        'Strictly BAN channel introductions, greetings, or warm-up filler in Beat 1.\n'
        '- Write Finley for the ear, not an essay: use natural contractions ("you\'re", "didn\'t", "that\'s", "it\'s"), '
        'short spoken sentences (6–12 words, none over 18, at most one dollar figure each), told to "you" by one '
        'narrator, with concrete money details (a $14.99 renewal hitting on a Tuesday, a 45-minute commute). '
        'No invented named characters, no weather or mood scene-setting, no "quietly"/"sneaky"/"Wait—look at" '
        'filler.\n'
        '- UNIVERSAL BEHAVIORAL MONEY MATH PURITY (MANDATORY): NEVER name specific banks, central banks, brokerages, '
        'or country-specific tax/retirement rules (NO 401k, IRA, ISA, IRS, HMRC, or local tax codes). Anchor 100% in '
        'universal behavioral money math: percentage fee drag, compound interest timing (age 25 vs. 35), minimum-payment '
        'debt traps, inflation purchasing-power erosion, shrinkflation/unit-price illusions, subscription creep, financing '
        'vs. cash opportunity cost, and mental accounting biases using clean "$" examples.\n'
        '- Write Finley\'s narration in clean, complete sentences ending in ".", "?", or "!" (no fragmented mid-clause periods) '
        'so sentence-level synthesis delivers natural falling pitch and crisp breath pauses while keeping total runtime inside 35–50s.\n'
        '- NEVER use AI clichés or robotic filler: "Furthermore", "Moreover", "It is important to note", "Delve", '
        '"In conclusion", "Let\'s dive in", "Today we are going to", "In this video", "In today\'s video", '
        '"Here\'s the catch", "Imagine this", "Crucially", "Game-changer", "Unlock", "Picture this", "Let\'s break this down", or textbook definitions.\n'
        '- Return a JSON object with:\n'
        '  * title: conversational, curiosity-driven human title strictly under 58 characters pairing a real universal everyday money angle with genuine curiosity using US "$" or currency-neutral framing ("%", hours, ratios—never UK-only "£" in title or Frame-1 hook; NO "X vs Y: The Truth!" or colon-heavy SEO templates)\n'
        '  * description: 2–3 short, natural, human sentences summarizing the everyday dilemma and math takeaway in plain English (zero keyword stuffing, zero hashtags, zero boilerplate)\n'
        '  * instagram_caption: optional 1–2 tight, save-worthy human reflection/rule sentences tailored to Instagram (zero YouTube wording or subscribe CTAs)\n'
        '  * tags: 3–5 specific universal personal finance search strings\n'
        '  * margin_rule: 7–15 words (~2.5s) ALWAYS starting with "Margin Rule: " (including the colon for a crisp pause), landing one memorable, save-worthy named rule or concrete series callback (e.g., "Margin Rule: price the unit weight, never the bag") with numbers spelled naturally and ending on an open forward-leading loop bridge (e.g., "—which explains why", "—before deciding whether to", or ", because") with NO terminal dead-stop period, passive question, verbal "subscribe"/"like"/"comment"/"follow for more" begging, or meta-stamp so it grammatically leads directly back into Beat 1\'s opening contradiction at t=0.0s\n'
        '  * beats: 5–6 objects (payoff beat lands the concrete dollar/time outcome plus a save-worthy series callback to the Margin Rule with ZERO subscribe/like/comment begging). Each beat has:\n'
        '- story_role, spoken_text, badge_text (max 34 chars; optional / empty "" if unused)\n'
        '- optional hook choices (beat 0 only): ["Option A", "Option B"] (two distinct strings up to 28 chars each; '
        'optional for story-driven Shorts when sentence one already states a clear financial contrast/stake)\n'
        f"- scene: {', '.join(cfg['scenes'])}\n"
        f"- pose: {', '.join(cfg['poses'])}\n"
        f"- camera_motion: {', '.join(cfg['camera_motions'])}\n"
        f"- pause_after_sec: {cfg['spoken_pause_sec']} after spoken beats, "
        f"{cfg['hook_pause_sec']} for hook, {(experiment or {}).get('thinking_pause_sec', cfg['thinking_pause_sec'])} for pause\n"
        '- optional chart: {"chart_type":"versus_dossier","side":"left","title":"Total interest","rows":'
        '[{"label":"3 years","value":"$400"},{"label":"5 years","value":"$700"}]}. '
        f'Choose chart_type from {", ".join(CHART_TYPES)} and never repeat the same chart_type on consecutive beats. '
        'Use a title at most 22 characters, labels at most 15, and values at most 12. '
        'Never use generic meta-labels like "THE MATH" or "THE CATCH" or fake verification/progress-ring badges. '
        'Match pose explaining_chart_left or explaining_chart_right to side. '
        'Omit chart on non-revelation beats.'
    )
    def _normalize_raw(raw_obj: dict) -> dict:
        if not isinstance(raw_obj, dict):
            return {}
        for beat in raw_obj.get('beats', []) if isinstance(raw_obj.get('beats'), list) else []:
            if not isinstance(beat, dict):
                continue
            role = beat.get('story_role')
            key = {'hook': 'hook_pause_sec', 'pause': 'thinking_pause_sec'}.get(role, 'spoken_pause_sec')
            low, high = cfg[key]
            suggested = beat.get('pause_after_sec')
            if type(suggested) not in (int, float) or not math.isfinite(suggested):
                suggested = (low + high) / 2
            beat['pause_after_sec'] = min(high, max(low, suggested))
            if role == 'pause':
                beat['scene'] = 'thinking_pause'
                beat['pose'] = 'thinking'
                beat['camera_motion'] = 'steady'
                beat['spoken_text'] = ''
                beat['badge_text'] = ''
                beat.pop('chart', None)
                if experiment and 'thinking_pause_sec' in experiment:
                    beat['pause_after_sec'] = experiment['thinking_pause_sec']
                continue
            if role == 'hook':
                if beat.get('pose') not in cfg.get('hook_poses', ['neutral', 'explaining', 'stressed', 'confident']):
                    beat['pose'] = 'explaining'
                if beat.get('camera_motion') not in ('steady', 'zoom_in'):
                    beat['camera_motion'] = 'steady'
            if isinstance(beat.get('badge_text'), str):
                beat['badge_text'] = strip_banned_meta_labels(beat['badge_text'])
            elif beat.get('badge_text') is None:
                beat['badge_text'] = ''
            chart = beat.get('chart')
            if role != 'revelation' and chart is not None:
                beat.pop('chart', None)
                chart = None
            has_valid_chart = (
                isinstance(chart, dict)
                and bool(chart)
                and isinstance(chart.get('rows'), list)
                and len(chart['rows']) > 0
            )
            if has_valid_chart:
                if isinstance(chart.get('title'), str):
                    chart['title'] = strip_banned_meta_labels(chart['title'])
                if isinstance(chart.get('top_badge'), str):
                    chart['top_badge'] = strip_banned_meta_labels(chart['top_badge'])
                if isinstance(chart.get('milestones'), list):
                    bad_ms = {'HOOK', 'TRAP', 'MATH', 'PAYOFF', 'PAUSE', 'ESCALATION', 'REVELATION', 'OUTRO'}
                    cleaned_ms = [
                        str(m).strip() for m in chart['milestones']
                        if str(m).strip() and str(m).strip().upper() not in bad_ms
                    ]
                    if len(cleaned_ms) >= 2:
                        chart['milestones'] = cleaned_ms
                    else:
                        chart.pop('milestones', None)
                side = chart.get('side')
                if side not in ('left', 'right'):
                    side = 'right'
                    chart['side'] = side
                beat['chart'] = infer_chart_spec(chart)
                beat['pose'] = f'explaining_chart_{side}'
            else:
                if chart is not None:
                    beat.pop('chart', None)
                if str(beat.get('pose') or '').startswith('explaining_chart_'):
                    beat['pose'] = 'explaining'
        beats_list = raw_obj.get('beats') or []
        hook_b = beats_list[0] if beats_list and isinstance(beats_list[0], dict) else {}
        hook_spoken = str(hook_b.get('spoken_text', ''))
        if isinstance(raw_obj.get('margin_rule'), str) and raw_obj['margin_rule'].strip():
            cleaned_rule = strip_banned_meta_labels(raw_obj['margin_rule'])
            if not cleaned_rule.casefold().startswith('margin rule'):
                cleaned_rule = f'Margin Rule: {cleaned_rule}'
            cleaned_rule = ensure_margin_rule_colon(cleaned_rule)
            raw_obj['margin_rule'] = bridge_margin_rule_to_hook(cleaned_rule, hook_spoken) or cleaned_rule
        elif not experiment:
            full_spoken = ' '.join(
                str(b.get('spoken_text') or '') for b in beats_list if isinstance(b, dict)
            )
            raw_obj['margin_rule'] = closing_line(
                theme_cfg.get('outro', {}),
                full_spoken,
                video_format='short',
                script_data=raw_obj,
            )
        raw_obj['topic_pillar'] = topic.get('topic_pillar') or infer_topic_pillar(
            topic.get('id', ''), topic.get('bucket', ''), str(raw_obj.get('title', ''))
        )
        raw_obj['hook_pattern'] = infer_hook_pattern(
            hook_spoken,
            choices=hook_b.get('choices') if isinstance(hook_b.get('choices'), list) else None,
            title=str(raw_obj.get('title', '')),
        )
        raw_obj['visual_recipe'] = target_recipe if target_recipe in VISUAL_RECIPES else infer_visual_recipe(raw_obj, topic)
        if is_story_mode:
            raw_obj['story_arc'] = 'everyday_45_55s'
        if topic.get('_companion_explainer_title'):
            raw_obj['companion_explainer_title'] = str(topic['_companion_explainer_title'])
        raw_obj['pinned_math_challenge'] = generate_pinned_math_challenge(raw_obj, topic=topic)
        # Ensure no two consecutive chart beats share the same chart_type
        prev_ctype = None
        for b in beats_list:
            if isinstance(b, dict) and isinstance(b.get('chart'), dict):
                ct = b['chart'].get('chart_type') or 'versus_dossier'
                if ct == prev_ctype:
                    ct = next((c for c in CHART_TYPES if c != prev_ctype), 'versus_dossier')
                    b['chart']['chart_type'] = ct
                prev_ctype = ct
        return repair_short_script(raw_obj, theme_cfg, experiment=experiment)

    from engine.agents.critic_agent import validate_script

    raw: dict = {}
    cur_prompt = prompt
    eff_primary = 'gemini-3-flash' if os.environ.get('GEMINI_API_KEY') else agent_cfg['primary']
    eff_timeout = 30
    eff_fallback = agent_cfg.get('fallback')
    if eff_primary == 'gemini-3-flash' and agent_cfg['primary'] not in ('gemini-3-flash', 'gemini-3.8-flash'):
        eff_fallback = ['gemini-3.8-flash', agent_cfg['primary']] + ([agent_cfg['fallback']] if agent_cfg.get('fallback') else [])
    for repair_try in range(3):
        try:
            candidate = generate_json(
                prompt=cur_prompt,
                model=eff_primary,
                thinking_level=agent_cfg.get('thinking_level'),
                timeout_sec=eff_timeout,
                fallback_model=eff_fallback,
                fallback_thinking_level=agent_cfg.get('fallback_thinking_level'),
            )
        except Exception as exc:
            print(f'[Script] Short LLM attempt failed ({type(exc).__name__}): {exc}', flush=True)
            return {}
        raw = _normalize_raw(candidate)
        if not raw:
            return {}
        # The two-paths format works its own totals and must match the narration; if it still can't after the
        # last try, the script ships as a classic Short (apply() drops the two_paths block).
        format_err = two_paths.apply(raw) if wants_two_paths else ''
        local_err = (
            format_err
            or validate_short_ai_slop_and_purity(raw)
            or validate_script(cfg, raw, experiment=experiment, story_mode=is_story_mode)
        )
        if not local_err and not experiment:
            blocked_titles = topic.get('blocked_titles') or []
            blocked_hooks = topic.get('blocked_hooks') or []
            beats_raw = raw.get('beats') or []
            hook_spoken = str(beats_raw[0].get('spoken_text', '')) if beats_raw and isinstance(beats_raw[0], dict) else ''
            local_err = (
                validate_title_variety(str(raw.get('title') or ''), blocked_titles)
                or validate_opening_variety(hook_spoken, blocked_hooks)
            )
        if local_err:
            print(f'[Script] Draft {repair_try + 1} failed local checks: {local_err[:240]}', flush=True)
        if not local_err or repair_try == 2:
            if format_err:
                # the story still works as a classic Short; drop the block so nothing downstream trusts its totals
                raw.pop('two_paths', None)
            return raw
        word_count = sum(len(str(b.get('spoken_text') or '').split()) for b in raw.get('beats', []) if isinstance(b, dict))
        cur_prompt = (
            f'{prompt}\n\nPrevious draft failed structural/pacing validation: {local_err} '
            f'(current total spoken words: {word_count}). Fix ONLY what failed while keeping exact arithmetic and '
            f'returning the complete corrected JSON object:\n{json.dumps(raw, ensure_ascii=False)}'
        )
    return raw
