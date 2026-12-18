import json
from pathlib import Path
import re

from engine.agents.planner_agent import format_video_brief
from engine.agents.script_packaging_rules import (
    ABRUPT_DEAD_STOP_RE,
    has_banned_display_stamp,
    has_banned_meta_label,
    has_uk_only_currency,
    validate_description_clean,
    validate_ending_and_ctas,
    validate_hook_opening,
    validate_packaging,
    validate_us_or_neutral_currency,
)
from engine.llm_client import generate_json
from engine.renderer.audio_mixer import measure_trailing_silence_sec
from engine.renderer.closing import is_loop_bridge_ending

MAX_SHORT_TRAILING_SILENCE_MS = 120.0


def validate_short_loop_ending(
    script_data: dict,
    *,
    trailing_silence_ms: float | None = None,
    audio_path: Path | None = None,
    require_loop_bridge: bool = True,
) -> str:
    """Reject abrupt dead-stop Short endings or trailing audio silence > 120 ms."""
    silence_ms = trailing_silence_ms
    if silence_ms is None and isinstance(script_data, dict) and script_data.get('trailing_silence_ms') is not None:
        try:
            silence_ms = float(script_data['trailing_silence_ms'])
        except (TypeError, ValueError):
            silence_ms = None
    if silence_ms is None and audio_path is not None:
        silence_ms = measure_trailing_silence_sec(Path(audio_path)) * 1000.0
    if silence_ms is not None and silence_ms > MAX_SHORT_TRAILING_SILENCE_MS:
        return (
            f'Short trailing audio silence {silence_ms:.0f}ms exceeds '
            f'{MAX_SHORT_TRAILING_SILENCE_MS:.0f}ms limit; trim tail under 80ms for a seamless loop.'
        )

    beats = script_data.get('beats') if isinstance(script_data, dict) else None
    last_spoken = ''
    if isinstance(beats, list) and beats and isinstance(beats[-1], dict):
        last_spoken = str(beats[-1].get('spoken_text') or '').strip()
    closing_text = str(
        (script_data or {}).get('closing_line')
        or (script_data or {}).get('margin_rule')
        or last_spoken
    ).strip()
    if not closing_text:
        return 'Short ending is empty; provide a Margin Rule loop bridge leading back into Beat 1.'

    if ABRUPT_DEAD_STOP_RE.search(closing_text) or (last_spoken and ABRUPT_DEAD_STOP_RE.search(last_spoken)):
        return 'Abrupt dead-stop ending on Short; bridge the final Margin Rule directly back into Beat 1.'
    if end_err := validate_ending_and_ctas(closing_text, closing_text, video_format='short'):
        return end_err
    if require_loop_bridge and not is_loop_bridge_ending(closing_text):
        return (
            'Abrupt dead-stop ending on Short: final Margin Rule / outro must grammatically and rhythmically '
            'lead directly back into Beat 1 without a terminal stop.'
        )
    return ''


def _hook_has_clear_stake(hook: dict, choices: object) -> bool:
    """Return True when the opening hook already presents a clear financial contrast/stake."""
    spoken = str(hook.get('spoken_text') or '').strip()
    if not spoken:
        return False
    if validate_hook_opening(spoken, require_numbers=True) == '':
        return True
    badge = str(hook.get('badge_text') or '').strip()
    if len(badge.split()) >= 2 and validate_hook_opening(spoken, require_numbers=False) == '':
        return True
    return isinstance(choices, list) and len(choices) == 2 and validate_hook_opening(spoken, require_numbers=False) == ''


def validate_script(cfg: dict, script_data: dict, experiment=None, *, story_mode: bool = False) -> str:
    beats = script_data.get('beats')
    if not isinstance(beats, list) or len(beats) not in (5, 6) or not all(isinstance(b, dict) for b in beats):
        return 'Expected five or six beat objects.'
    roles = ['hook', 'escalation', 'pause'] + ['revelation'] * (len(beats) - 4) + ['payoff']
    if [beat.get('story_role') for beat in beats] != roles:
        return f'Use this exact beat order: {roles}.'

    for field, limit in (('title', 58), ('description', 500)):
        value = script_data.get(field)
        if field == 'title' and isinstance(value, str):
            low_t = value.casefold()
            if 'margin of math' in low_t:
                return 'Remove "| Margin of Math" from the title.'
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
            if field == 'title':
                return 'Provide a Search + Curiosity hybrid title of 1–58 characters.'
            return f'Provide a nonempty {field} of at most {limit} characters.'
    tags = script_data.get('tags')
    if not isinstance(tags, list) or not 3 <= len(tags) <= 5 or not all(isinstance(tag, str) and tag.strip() for tag in tags):
        return 'Provide three to five nonempty, relevant tags.'
    margin_rule = script_data.get('margin_rule')
    if margin_rule is not None:
        if not isinstance(margin_rule, str) or not 1 <= len(margin_rule.strip()) <= 140:
            return 'Provide a nonempty margin_rule of at most 140 characters.'
        if has_banned_meta_label(margin_rule):
            return 'Remove banned meta-labels from margin_rule.'
        if ABRUPT_DEAD_STOP_RE.search(margin_rule):
            return 'Reject abrupt dead-stop phrasing in margin_rule; bridge back into Beat 1.'
        if rule_err := validate_ending_and_ctas(margin_rule, margin_rule, video_format='short'):
            return rule_err

    for beat in beats:
        role = beat['story_role']
        for key, options in (('scene', cfg['scenes']), ('pose', cfg['poses']), ('camera_motion', cfg['camera_motions'])):
            if beat.get(key) not in options:
                return f'Invalid {key} on {role}.'
        text = beat.get('spoken_text')
        badge = '' if beat.get('badge_text') is None else beat.get('badge_text')
        if not isinstance(text, str) or not isinstance(badge, str) or len(badge) > 34:
            return f'Provide spoken_text and badge_text strings on {role}; badge limit is 34 characters.'
        if has_banned_meta_label(text) or has_banned_display_stamp(badge):
            return f'Remove banned meta-labels ("LEDGER", "VERIFIED", "THE MATH", "THE CATCH", or ACT/BEAT stamps) on {role} and use concrete numbers.'
        if re.search(r'\b(?:subscribe|share this with a friend)\b', text, re.I):
            return 'Drop verbal subscribe/share phrases. End on one clean takeaway or single binary-choice question.'
        pause = beat.get('pause_after_sec')
        low, high = cfg[{'hook': 'hook_pause_sec', 'pause': 'thinking_pause_sec'}.get(role, 'spoken_pause_sec')]
        if role == 'pause' and experiment and 'thinking_pause_sec' in experiment:
            low = high = experiment['thinking_pause_sec']
        if type(pause) not in (int, float) or not low <= pause <= high:
            return f'Use a {low}–{high} second pause_after_sec on {role}.'
        if role == 'pause':
            if text.strip() or badge.strip() or beat['scene'] != 'thinking_pause' or beat['pose'] != 'thinking' or beat['camera_motion'] != 'steady':
                return 'The pause needs the thinking scene and pose, steady camera, and empty speech and badge.'
        elif not text.strip() or beat['scene'] == 'thinking_pause':
            return f'{role} needs speech and a non-pause scene.'

        chart = beat.get('chart')
        if not chart:
            if chart is not None and chart != {}:
                return 'Charts belong on revelations and require a left or right side.'
            if beat['pose'].startswith('explaining_chart_'):
                return 'Use chart poses only with chart data.'
            continue
        if role != 'revelation' or not isinstance(chart, dict) or chart.get('side') not in ('left', 'right'):
            return 'Charts belong on revelations and require a left or right side.'
        if beat['pose'] != f"explaining_chart_{chart['side']}":
            return 'Match the chart pose to the card side.'
        title, rows = chart.get('title'), chart.get('rows')
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 22 or not isinstance(rows, list) or len(rows) != 2:
            return 'Chart needs a short title with a unit or basis as needed, and two comparison rows.'
        if has_banned_display_stamp(title):
            return f'Remove banned meta-labels or ACT/BEAT stamps from chart title on {role}.'
        equations = chart.get('equations')
        if equations is not None and not (
            isinstance(equations, list) and len(equations) == 2
            and all(isinstance(s, str) and 0 < len(s.strip()) <= 22 for s in equations)
        ):
            return 'Provide exactly two short equations in row order.'
        for row in rows:
            if not isinstance(row, dict) or any(
                not isinstance(row.get(key), str) or not 1 <= len(row[key].strip()) <= limit
                for key, limit in (('label', 15), ('value', 12))
            ):
                return 'Chart rows require short label and value strings.'

    hook = beats[0]
    choices = hook.get('choices')
    is_story_arc = experiment is None and (story_mode or script_data.get('story_arc') == 'everyday_45_55s')
    has_opening_stake = experiment is None and _hook_has_clear_stake(hook, choices)
    max_choice_chars = 30 if (is_story_arc or has_opening_stake) else 22

    if choices is not None and choices != []:
        normalized_choices = [
            (c.get('label', '') if isinstance(c, dict) else c)
            for c in choices
        ] if isinstance(choices, list) else []
        if not (
            isinstance(choices, list) and len(normalized_choices) == 2
            and all(isinstance(label, str) and 0 < len(label.strip()) <= max_choice_chars for label in normalized_choices)
            and normalized_choices[0].strip().casefold() != normalized_choices[1].strip().casefold()
        ):
            return f'Give the hook two distinct visible choices, at most {max_choice_chars} characters each.'
    elif cfg.get('require_choices') and not (is_story_arc and has_opening_stake) and not has_opening_stake:
        return 'Give the hook a clear financial contrast/number or two distinct visible choices.'

    hook_words_range = cfg.get('story_hook_words', [4, 13]) if (is_story_arc or has_opening_stake) else cfg['hook_words']
    min_words, max_words = hook_words_range
    if not min_words <= len(hook['spoken_text'].split()) <= max_words:
        return f'Hook must be {min_words}–{max_words} words.'
    hook_badge = (hook.get('badge_text') or '').strip()
    if hook_badge:
        if uk_err := validate_us_or_neutral_currency(hook_badge, context='Frame-1 hook badges'):
            return uk_err
    for c_item in (choices or []):
        c_label = c_item.get('label', '') if isinstance(c_item, dict) else c_item
        if isinstance(c_label, str) and has_uk_only_currency(c_label):
            return 'Use US "$" or currency-neutral framing on Frame-1 choice cards; avoid UK-only "£" currency drag.'
    badge_words = len(hook_badge.split()) if hook_badge else 0
    if experiment is not None or not (is_story_arc or has_opening_stake):
        if not 2 <= badge_words <= 4:
            return 'Give the hook a concrete 2–4 word badge.'
    elif badge_words > 6:
        return 'Keep any optional opening badge concise (at most 6 words and 34 characters).'
    if hook['camera_motion'] not in ('steady', 'zoom_in') or hook['pose'] not in cfg['hook_poses']:
        return 'Open with a front-facing pose and steady camera or a modest push.'
    if len({b['scene'] for b in beats if b['story_role'] != 'pause'}) < 2:
        return 'Use at least two distinct non-pause scenes.'
    words = sum(len(b['spoken_text'].split()) for b in beats)
    if is_story_arc and cfg.get('story_word_count'):
        sw_low, sw_high = cfg['story_word_count']
        if not sw_low <= words <= sw_high:
            return f'Narration has {words} words. Target {sw_low}–{sw_high} words for a 30–40s everyday story-arc Short.'
    elif not cfg['word_count'][0] <= words <= cfg['word_count'][1]:
        return f'Narration has {words} words. Target the configured range {cfg["word_count"]}.'

    text_parts = [script_data['title'], script_data['description']]
    if isinstance(margin_rule, str) and margin_rule.strip():
        text_parts.append(margin_rule.strip())
    for b in beats:
        text_parts.extend([str(b.get('spoken_text') or ''), str(b.get('badge_text') or '')])
        for c in b.get('choices') or []:
            if isinstance(c, str):
                text_parts.append(c)
            elif isinstance(c, dict) and isinstance(c.get('label'), str):
                text_parts.append(c['label'])
        chart = b.get('chart')
        if isinstance(chart, dict):
            text_parts.append(str(chart.get('title', '')))
            text_parts.extend(str(eq) for eq in (chart.get('equations') or []))
            for row in chart.get('rows') or []:
                if isinstance(row, dict):
                    text_parts.extend([str(row.get('label', '')), str(row.get('value', ''))])
    if desc_err := validate_description_clean(script_data['description'], video_format='short'):
        return desc_err
    packaging_error = validate_packaging(
        script_data['title'],
        beats[0]['spoken_text'],
        beats[-1]['spoken_text'],
        ' '.join(text_parts),
        require_hook_numbers=(experiment is None),
        video_format='short',
    )
    if packaging_error:
        return packaging_error
    return ''


def validate_experiment(script_data: dict, experiment: dict) -> str:
    beats = script_data['beats']
    hook = beats[0]
    for beat_key, trial_key in (('spoken_text', 'hook'), ('badge_text', 'badge'), ('scene', 'opening_scene')):
        if hook[beat_key].strip() != experiment[trial_key]:
            return f'Use the trial opening {beat_key} exactly: {experiment[trial_key]}'
    limit = experiment.get('escalation_max_words')
    if limit is not None and len(beats[1]['spoken_text'].split()) > limit:
        return f'The trial escalation must have at most {limit} spoken words.'
    pause = experiment.get('thinking_pause_sec')
    if pause is not None and beats[2]['pause_after_sec'] != pause:
        return f'The assigned trial requires a {pause}-second thinking pause.'
    revelations = [beat for beat in beats if beat['story_role'] == 'revelation']
    if experiment.get('bag_offers') and len(revelations) != 2:
        return 'Use two revelations, one narrated division per bag in offer order.'
    chart_rule = experiment.get('first_revelation_chart')
    if chart_rule == 'required' and not revelations[0].get('chart'):
        return 'The assigned trial requires the evidence card in the first revelation.'
    if chart_rule == 'forbidden' and any(beat.get('chart') for beat in revelations):
        return 'The assigned trial requires spoken proof without a chart.'
    return ''


_ROUNDING_CMP_RE = re.compile(
    r'([\$£€]?\s*\d[\d,]*(?:\.\d+)?%?)\s*(?:vs\.?|versus|instead\s+of|not|rather\s+than|should\s+be|actually)\s*([\$£€]?\s*\d[\d,]*(?:\.\d+)?%?)',
    re.IGNORECASE,
)


def _is_minor_rounding_nitpick(reason: str) -> bool:
    """Return True when critic rejection is purely a <= $1.00 / <= 0.5% rounding or day-count discrepancy."""
    txt = str(reason or '')
    if not txt:
        return False
    m = _ROUNDING_CMP_RE.search(txt)
    if not m:
        return False
    try:
        a = float(re.sub(r'[^0-9.]', '', m.group(1)))
        b = float(re.sub(r'[^0-9.]', '', m.group(2)))
    except ValueError:
        return False
    if a <= 0 or b <= 0:
        return False
    diff = abs(a - b)
    rel = diff / max(a, b)
    return diff <= 1.0 or rel <= 0.005


def critique_script(
    theme_cfg: dict, models_cfg: dict, script_data: dict, *, experiment: dict | None = None,
    story_mode: bool | None = None, trailing_silence_ms: float | None = None,
    audio_path: Path | None = None,
    brief: dict | None = None,
) -> tuple[bool, str]:
    cfg = theme_cfg['script']
    is_story_mode = (experiment is None) if story_mode is None else bool(story_mode and experiment is None)
    reason = validate_script(cfg, script_data, experiment, story_mode=is_story_mode)
    if reason:
        return False, reason

    loop_err = validate_short_loop_ending(
        script_data,
        trailing_silence_ms=trailing_silence_ms,
        audio_path=audio_path,
        require_loop_bridge=(experiment is None and bool(script_data.get('closing_line') or script_data.get('margin_rule'))),
    )
    if loop_err:
        return False, loop_err

    if experiment:
        reason = validate_experiment(script_data, experiment)
        if reason:
            return False, reason

    banned = theme_cfg.get('compliance', {}).get('banned_phrases', [])
    combined = json.dumps(script_data, ensure_ascii=False).lower()
    for phrase in banned:
        if re.search(r'\b' + re.escape(phrase.lower()) + r'\b', combined):
            return False, f'Contains restricted phrase {phrase!r}.'

    agent_cfg = models_cfg['agents']['critic']
    prompt = Path(cfg['critic_prompt_path']).read_text(encoding='utf-8')
    prompt += (
        '\nMath rounding tolerance: allow ±$1.00 or ±0.5% rounding and day-count tolerance on compound interest, '
        'APR, and fee figures (e.g., accept $1,025.38 vs $1,025.35 without rejecting).'
    )
    if experiment:
        prompt += '\nCheck that this assigned trial preserves its example numbers and proof order: ' + json.dumps(experiment, ensure_ascii=False)
    elif is_story_mode:
        prompt += (
            '\nStory-mode guidance: do NOT reject a 35–50s everyday story Short solely for omitting `choices` or a '
            '2–4 word `badge_text` when sentence one already presents a clear financial contrast/stake. '
            'DO reject abrupt dead-stop endings and require `margin_rule` to bridge grammatically and rhythmically back into Beat 1.'
        )
    from engine.agents import two_paths

    if two_paths.is_two_paths(script_data):
        prompt += '\n' + two_paths.CRITIC_NOTE
    brief_text = format_video_brief(brief or {})
    if brief_text:
        prompt += (
            '\nThe planner set this brief. Reject the script if it breaks a must-avoid item or misses the angle; '
            'otherwise judge it on the requirements above:\n' + brief_text
        )
    try:
        verdict = generate_json(
            prompt=prompt + '\n' + json.dumps(script_data, ensure_ascii=False),
            model=agent_cfg['primary'],
            thinking_level=agent_cfg.get('thinking_level'),
            timeout_sec=agent_cfg.get('timeout_sec', 75),
            fallback_model=agent_cfg.get('fallback'),
            fallback_thinking_level=agent_cfg.get('fallback_thinking_level'),
        )
    except json.JSONDecodeError:
        return False, 'Critic returned invalid JSON.'
    except RuntimeError as exc:
        return False, f'Critic temporarily unavailable: {exc}'
    if not isinstance(verdict, dict) or type(verdict.get('approved')) is not bool:
        return False, 'Critic did not return a boolean approval.'
    reason_txt = str(verdict.get('reason') or 'Revise the opening claim and proof.')
    approved = verdict['approved']
    if not approved and _is_minor_rounding_nitpick(reason_txt):
        print(f'WARNING: Accepting script within ±$1.00 / ±0.5% rounding tolerance: {reason_txt}', flush=True)
        approved, reason_txt = True, f'Approved within rounding tolerance ({reason_txt})'
    if approved and not experiment:
        # Obviousness gate (engine/agents/obviousness_gate.py): a correct but generic tip still fails.
        from engine.agents import obviousness_gate

        obvious, why = obviousness_gate.judge(models_cfg, script_data, generate=generate_json)
        if obvious:
            return False, why
    return approved, reason_txt
