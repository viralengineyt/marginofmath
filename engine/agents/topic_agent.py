import json
from pathlib import Path
import random
import re

from engine.agents.script_memory import (
    DEFAULT_RECENT_SCRIPTS_PATH,
    extract_key_numbers,
    is_variation_duplicate,
    load_recent_scripts,
    normalize_number_core,
)
from engine.agents.script_packaging_rules import (
    classify_opening_structure,
    classify_title_pattern,
    has_ai_cliche,
    has_uk_only_currency,
    validate_universal_money_math_purity,
)
from engine.agents.planner_agent import build_video_brief
from engine.agents.strategy_store import (
    DEFAULT_STRATEGY_WEIGHTS_PATH,
    HOOK_PATTERNS,
    VISUAL_RECIPES,
    WEIGHT_FLOOR,
    infer_topic_pillar,
    load_strategy_weights,
    weighted_choice_from_weights,
)
from engine.llm_client import generate_json


DEFAULT_INSIGHTS_JSON = Path('data/analytics_insights.json')
DEFAULT_INSIGHTS_MD = Path('data/analytics_insights.md')


def _normalize_text(text: str) -> str:
    return re.sub(r'[^a-z0-9\s]+', ' ', text.casefold()).strip()


def _content_tokens(text: str) -> set[str]:
    return {w for w in _normalize_text(text).split() if len(w) >= 4}


def _is_similar_text(candidate: str, existing_list: list[str], threshold: float = 0.65) -> bool:
    cand_norm = _normalize_text(candidate)
    if not cand_norm:
        return False
    cand_tokens = _content_tokens(candidate)
    for item in existing_list:
        item_norm = _normalize_text(item)
        if not item_norm:
            continue
        if cand_norm == item_norm:
            return True
        item_tokens = _content_tokens(item)
        if cand_tokens and item_tokens:
            overlap = len(cand_tokens & item_tokens) / len(cand_tokens | item_tokens)
            if overlap >= threshold:
                return True
    return False


def _has_back_to_back_numbers(candidate_texts: list[str], prev_numbers: list[str]) -> bool:
    if not prev_numbers:
        return False
    prev_cores = {normalize_number_core(n) for n in prev_numbers if normalize_number_core(n)}
    if not prev_cores:
        return False
    cand_numbers = extract_key_numbers(*candidate_texts)
    cand_cores = {normalize_number_core(n) for n in cand_numbers if normalize_number_core(n)}
    if not cand_cores:
        return False
    shared = cand_cores & prev_cores
    # Block if 2+ key numbers repeat back-to-back (e.g. $120 vs $132) or all candidate numbers match.
    return len(shared) >= 2 or (len(cand_cores) == 1 and cand_cores <= prev_cores)


def load_retention_context(
    insights_json: Path = DEFAULT_INSIGHTS_JSON,
    insights_md: Path = DEFAULT_INSIGHTS_MD,
) -> dict:
    """Read data/analytics_insights.json (or .md fallback) for Agent 1 & Agent 2."""
    if insights_json.exists():
        try:
            data = json.loads(insights_json.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                ri = data.get('retention_insights') or {}
                return {
                    'status': data.get('status', ''),
                    'mcp_sources': data.get('mcp_sources', []),
                    'videos_analyzed': len(data.get('videos') or []),
                    'hook_guidance': ri.get('hook_guidance', ''),
                    'pacing_guidance': ri.get('pacing_guidance', ''),
                    'ending_guidance': ri.get('ending_guidance', ''),
                    'avg_hook_retention_pct': ri.get('avg_hook_retention_pct'),
                    'avg_mid_retention_pct': ri.get('avg_mid_retention_pct'),
                    'avg_end_retention_pct': ri.get('avg_end_retention_pct'),
                }
        except (OSError, json.JSONDecodeError):
            pass
    if insights_md.exists():
        try:
            text = insights_md.read_text(encoding='utf-8').strip()
            if text:
                return {'markdown_summary': text[:1200]}
        except OSError:
            pass
    return {}


def score_topic_candidate(
    row: dict,
    full_strategy: dict,
    *,
    pending_outlier_pillars: set[str] | None = None,
    pending_outlier_topic_ids: set[str] | None = None,
) -> float:
    """Score a topic candidate using pillar weights, proven channel winners, and queued outlier boosts."""
    pillar_weights = (full_strategy.get('weights') or {}).get('topic_pillar') or {}
    tid = str(row.get('id') or '').strip()
    pillar = infer_topic_pillar(tid, str(row.get('bucket', '')), str(row.get('idea', '')))
    score = max(WEIGHT_FLOOR, float(pillar_weights.get(pillar, 1.0 / 6.0)))
    winners = full_strategy.get('proven_channel_winners') or {}
    if isinstance(winners, dict):
        for spec in winners.values():
            if not isinstance(spec, dict):
                continue
            mult = float(spec.get('score_multiplier') or 1.0)
            if tid and tid in (spec.get('topic_ids') or []):
                score *= max(1.0, mult)
                break
            if pillar and spec.get('topic_pillar') == pillar:
                score *= max(1.0, 1.0 + (mult - 1.0) * 0.5)
    if pending_outlier_topic_ids and tid in pending_outlier_topic_ids:
        score *= 1.35
    elif pending_outlier_pillars and pillar in pending_outlier_pillars:
        score *= 1.18
    return round(score, 4)


def pick_topic(
    theme_cfg: dict,
    models_cfg: dict,
    history_path: Path,
    *,
    exclude_ids: set[str] | None = None,
    planned_topic_id: str | None = None,
    recent_scripts_path: Path = DEFAULT_RECENT_SCRIPTS_PATH,
    insights_json: Path = DEFAULT_INSIGHTS_JSON,
    insights_md: Path = DEFAULT_INSIGHTS_MD,
    strategy_weights_path: Path = DEFAULT_STRATEGY_WEIGHTS_PATH,
) -> dict:
    retention_context = load_retention_context(insights_json, insights_md)
    recent_scripts = load_recent_scripts(recent_scripts_path, history_path)
    full_strategy = load_strategy_weights(strategy_weights_path)
    strategy_weights = full_strategy.get('weights', {})
    streak_winners = (full_strategy.get('streak_winners') or {}).get('winners') or []
    outlier_queue_raw = ((full_strategy.get('outlier_cloning') or {}).get('queue') or [])
    pillar_weights = strategy_weights.get('topic_pillar', {})
    hook_weights = strategy_weights.get('hook_pattern', {})
    recipe_weights = strategy_weights.get('visual_recipe', {})

    cfg = theme_cfg['topic']
    catalog = json.loads(Path(cfg['catalog_path']).read_text(encoding='utf-8'))
    if planned_topic_id is not None:
        planned = next((row for row in catalog if row['id'] == planned_topic_id), None)
        if planned is None:
            raise ValueError(f'Retention trial references unknown topic {planned_topic_id!r}.')
        enriched = {
            **planned,
            'topic_pillar': infer_topic_pillar(planned['id'], planned.get('bucket', ''), planned.get('idea', '')),
            'target_hook_pattern': weighted_choice_from_weights(list(HOOK_PATTERNS), hook_weights),
            'target_visual_recipe': weighted_choice_from_weights(list(VISUAL_RECIPES), recipe_weights),
        }
        if retention_context:
            enriched['retention_guidance'] = retention_context
        return enriched

    allowed = cfg.get('story_topics')
    if allowed:
        catalog = [row for row in catalog if row['id'] in allowed]
        if not catalog:
            raise ValueError('No configured story topics match the catalog.')
    skipped = exclude_ids or set()
    catalog = [row for row in catalog if row['id'] not in skipped] or catalog

    history = json.loads(history_path.read_text(encoding='utf-8')) if history_path.exists() else []
    recent = history[-35:]
    recent_ids = {record.get('topic_id') for record in recent}
    recent_titles = {str(record.get('title', '')).casefold().split(' | ')[0].strip() for record in recent}
    recent_titles.update(
        str(entry.get('title', '')).casefold().split(' | ')[0].strip()
        for entry in recent_scripts[-35:]
        if entry.get('title')
    )

    candidates = [
        row for row in catalog
        if row['id'] not in recent_ids and row['idea'].casefold() not in recent_titles
    ]
    if not candidates:
        cooldown_count = max(0, min(len(catalog) - 1, 6))
        cooldown_ids = {
            r.get('topic_id') for r in history[-cooldown_count:] if r.get('topic_id')
        } | {
            e.get('topic_id') for e in recent_scripts[-cooldown_count:] if e.get('topic_id')
        }
        candidates = [row for row in catalog if row['id'] not in cooldown_ids] or catalog

    last_bucket = history[-1].get('bucket') if history else None
    last_pillar = ''
    if history:
        last_rec = history[-1]
        last_pillar = infer_topic_pillar(
            str(last_rec.get('topic_id', '')),
            str(last_rec.get('bucket', '')),
            str(last_rec.get('title', '')),
            str(last_rec.get('opening_hook', '')),
        )
    elif recent_scripts:
        last_entry = recent_scripts[-1]
        last_pillar = infer_topic_pillar(
            str(last_entry.get('topic_id', '')),
            '',
            str(last_entry.get('title', '')),
            str(last_entry.get('hook_line', '')),
        )
    candidates = [row for row in candidates if row['bucket'] != last_bucket] or candidates
    if last_pillar:
        candidates = [
            row for row in candidates
            if infer_topic_pillar(row['id'], row.get('bucket', ''), row.get('idea', '')) != last_pillar
        ] or candidates
    recent_openers = {
        record.get('opening_scene') or (record.get('scenes_used') or [None])[0]
        for record in history[-2:]
    }
    candidates = [row for row in candidates if row['opening_scene'] not in recent_openers] or candidates

    valid_outlier_queue = [
        q for q in outlier_queue_raw
        if isinstance(q, dict)
        and str(q.get('status') or 'pending') == 'pending'
        and not is_variation_duplicate(q, recent_scripts, history)
    ]
    pending_outlier_pillars = {str(q.get('topic_pillar') or '') for q in valid_outlier_queue if q.get('topic_pillar')}
    pending_outlier_topic_ids = {str(q.get('topic_id') or '') for q in valid_outlier_queue if q.get('topic_id')}

    candidate_weights = [
        score_topic_candidate(
            row,
            full_strategy,
            pending_outlier_pillars=pending_outlier_pillars,
            pending_outlier_topic_ids=pending_outlier_topic_ids,
        )
        for row in candidates
    ]
    picked = random.choices(candidates, weights=candidate_weights, k=1)[0]
    topic_pillar = infer_topic_pillar(picked['id'], picked.get('bucket', ''), picked.get('idea', ''))
    target_hook_pattern = weighted_choice_from_weights(list(HOOK_PATTERNS), hook_weights)
    target_visual_recipe = weighted_choice_from_weights(list(VISUAL_RECIPES), recipe_weights)
    matched_outlier = next(
        (
            q for q in valid_outlier_queue
            if q.get('topic_id') == picked['id'] or q.get('topic_pillar') == topic_pillar
        ),
        None,
    )

    blocked_scenarios = [
        str(entry.get('premise') or entry.get('scenario') or '').strip()
        for entry in recent_scripts[-20:]
        if entry.get('premise') or entry.get('scenario')
    ]
    blocked_hooks = [
        str(entry.get('hook_line', '')).strip()
        for entry in recent_scripts[-8:]
        if entry.get('hook_line')
    ]
    blocked_closings = [
        str(entry.get('closing_line', '')).strip()
        for entry in recent_scripts[-6:]
        if entry.get('closing_line')
    ]
    blocked_titles = [
        str(entry.get('title', '')).strip()
        for entry in recent_scripts[-6:]
        if entry.get('title')
    ]
    last_title_pattern = classify_title_pattern(blocked_titles[-1]) if blocked_titles else {}
    last_opening_structure = (
        str(recent_scripts[-1].get('opening_structure') or '').strip()
        or (classify_opening_structure(blocked_hooks[-1]) if blocked_hooks else '')
    ) if recent_scripts else ''
    last_numbers = recent_scripts[-1].get('key_numbers', []) if recent_scripts else []
    recent_core_numbers = [
        num
        for entry in recent_scripts[-3:]
        for num in (entry.get('key_numbers') or [])
    ]

    gate_context = (
        '\nPre-run gate constraints (MUST obey):\n'
        + '- Avoid repeating these recent titles/angles: ' + json.dumps([record.get('title') for record in recent[-12:]], ensure_ascii=False)
        + '\n- Avoid duplicating these recent scenarios: ' + json.dumps(blocked_scenarios[-10:], ensure_ascii=False)
        + '\n- Do NOT reuse these recent opening hooks: ' + json.dumps(blocked_hooks, ensure_ascii=False)
        + '\n- Do NOT repeat these recent closing lines / Margin Rules: ' + json.dumps(blocked_closings, ensure_ascii=False)
        + '\n- Do NOT reuse the immediately preceding video\'s key numbers: ' + json.dumps(last_numbers, ensure_ascii=False)
        + (f"\n- Vary title structure away from recent titles (last pattern={last_title_pattern.get('signature', '')}): {json.dumps(blocked_titles[-3:], ensure_ascii=False)}" if blocked_titles else '')
        + (f"\n- Vary opening sentence structure away from last video's '{last_opening_structure}'." if last_opening_structure else '')
    )
    if retention_context:
        gate_context += '\n- Retention insights to sharpen hook, pacing, and story-matched ending: ' + json.dumps(retention_context, ensure_ascii=False)
    if streak_winners:
        short_followups = [
            {'pillar': w.get('topic_pillar'), 'title': w.get('title'), 'variations': w.get('followup_variations', [])[:2]}
            for w in streak_winners[:3]
        ]
        gate_context += '\n- Active >=3x streak-winner follow-up opportunities (spin fresh numbers/angles): ' + json.dumps(short_followups, ensure_ascii=False)
    if matched_outlier:
        gate_context += '\n- Active deduplicated outlier-cloning angle variation: ' + json.dumps(
            {
                'variation_slot': matched_outlier.get('variation_slot'),
                'variation_type': matched_outlier.get('variation_type'),
                'prompt_hint': matched_outlier.get('prompt_hint'),
                'target_opening_structure': matched_outlier.get('target_opening_structure'),
            },
            ensure_ascii=False,
        )
    gate_context += (
        f'\n- Strategy weights selection: topic_pillar={topic_pillar}, '
        f'target_hook_pattern={target_hook_pattern}, target_visual_recipe={target_visual_recipe}.'
        '\n- Currency framing lock: use US "$" or currency-neutral framing ("%", hours, ratios) in title and Frame-1 hook '
        '(never UK-only "£" in titles, hooks, or thumbnails; natural UK/US details remain fine in body examples).'
        '\n- Everyday universal story focus: put Finley inside a relatable household money dilemma '
        '(first salary after rent/commute, 0% APR car deal trap, daily habit vs. house deposit, or debt vs. emergency buffer) '
        'with a clear human stake and turning point.'
    )

    agent_cfg = models_cfg['agents']['topic']
    base_prompt = (
        Path(cfg['prompt_path']).read_text(encoding='utf-8')
        + '\nAssigned topic: ' + json.dumps(picked, ensure_ascii=False)
        + gate_context
    )

    angle: dict = {}
    prompt = base_prompt
    for _ in range(2):
        try:
            raw = generate_json(
                prompt=prompt,
                model=agent_cfg['primary'],
                thinking_level=agent_cfg.get('thinking_level'),
                timeout_sec=agent_cfg.get('timeout_sec', 45),
                fallback_model=agent_cfg.get('fallback'),
                fallback_thinking_level=agent_cfg.get('fallback_thinking_level'),
            )
        except (RuntimeError, json.JSONDecodeError):
            raw = {}
        candidate_angle = {
            key: raw[key].strip()
            for key in ('title', 'contrarian_objection', 'scenario', 'math_insight', 'human_stake', 'turning_point')
            if isinstance(raw, dict) and isinstance(raw.get(key), str) and raw[key].strip()
        }
        if not all(key in candidate_angle for key in ('scenario', 'contrarian_objection', 'math_insight')):
            candidate_angle = {}
            break

        rejection_reasons = []
        if candidate_angle.get('title', '').casefold().strip() in recent_titles:
            rejection_reasons.append('title duplicates a recent video')
        if _is_similar_text(candidate_angle['scenario'], blocked_scenarios):
            rejection_reasons.append('scenario duplicates a recent scenario')
        if _is_similar_text(candidate_angle['contrarian_objection'], blocked_hooks, threshold=0.75):
            rejection_reasons.append('opening hook duplicates a recent hook')
        if any(has_ai_cliche(candidate_angle.get(k, '')) for k in ('title', 'contrarian_objection', 'scenario', 'math_insight')):
            rejection_reasons.append('contains robotic AI cliché phrasing')
        if has_uk_only_currency(candidate_angle.get('title', '')) or has_uk_only_currency(candidate_angle.get('contrarian_objection', '')):
            rejection_reasons.append('uses UK-only £ currency in title or Frame-1 hook (use US "$" or currency-neutral framing)')
        if validate_universal_money_math_purity(' '.join(candidate_angle.get(k, '') for k in candidate_angle)):
            rejection_reasons.append('names a bank or institution or cites a country tax code (keep it universal behavioral money math)')
        if _has_back_to_back_numbers(
            [candidate_angle['scenario'], candidate_angle['math_insight'], candidate_angle.get('title', '')],
            recent_core_numbers if recent_core_numbers else last_numbers,
        ):
            rejection_reasons.append(f'reuses recent key numbers from {last_numbers or recent_core_numbers}')

        if not rejection_reasons:
            angle = candidate_angle
            break
        prompt = (
            base_prompt
            + '\nPrevious candidate rejected by pre-run gate because: '
            + '; '.join(rejection_reasons)
            + '. Pick fresh everyday numbers, a distinct scenario, and a distinct hook.'
        )

    result = {
        **picked,
        **angle,
        'topic_pillar': topic_pillar,
        'target_hook_pattern': target_hook_pattern,
        'target_visual_recipe': target_visual_recipe,
    }
    if retention_context:
        result['retention_guidance'] = retention_context
    try:
        result['video_brief'] = build_video_brief(result, insights_json)
    except Exception as exc:  # the brief is guidance; never block a run on it
        print(f'[Planner] brief skipped ({type(exc).__name__}): {exc}', flush=True)
    if matched_outlier:
        result['outlier_variation'] = matched_outlier
    if blocked_hooks:
        result['blocked_hooks'] = blocked_hooks
    if blocked_titles:
        result['blocked_titles'] = blocked_titles
    if last_title_pattern:
        result['blocked_title_pattern'] = last_title_pattern
    if last_opening_structure:
        result['blocked_opening_structure'] = last_opening_structure
    if blocked_closings:
        result['blocked_closings'] = blocked_closings
    if last_numbers:
        result['blocked_last_numbers'] = last_numbers
    return result
