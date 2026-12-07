"""Generate and render the weekly landscape edition (1920x1080 @ 24fps)."""
import argparse
import asyncio
from array import array
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import wave

from PIL import Image, ImageDraw
import yaml
from engine.agents.analytics_ingestion import ingest_youtube_analytics
from engine.agents.director_agent import direct
from engine.agents.script_memory import load_recent_scripts, record_recent_script
from engine.agents.script_packaging_rules import has_banned_meta_label, strip_banned_meta_labels, validate_packaging
from engine.agents.strategy_store import (
    DEFAULT_ANALYTICS_STATE_PATH,
    DEFAULT_STRATEGY_WEIGHTS_PATH,
    WEIGHT_FLOOR,
    infer_topic_pillar,
    load_analytics_state,
    load_strategy_weights,
)
from engine.agents.topic_agent import load_retention_context
from engine.llm_client import generate_json
from engine.renderer.audio_mixer import _caption_chunks, _synth_tts, mix_soundtrack, PacingError
from engine.renderer.closing import closing_line
from engine.renderer.design_tokens import (
    PALETTE,
    cubic_bezier_ease,
    draw_editorial_plate,
    draw_tracked_text,
    ffmpeg_bin,
    fit_font,
    load_mono_font,
    load_sans_font,
    micro_beat_slices,
    surface_tokens,
)
from engine.renderer.finley_rig import render_finley_rig
from engine.renderer.pilot_art import set_art
from engine.renderer.speech_graphics import bar_cue, cue_end, progress_bar

THEME = Path('config/themes/money_psychology')
HISTORY = Path('memory/longform.json')
FPS = 24
SAMPLES = 24000 // FPS

_DEFAULT_LONGFORM_TIERS = {
    'standard_4_5m': {
        'duration_sec': [240, 300],
        'target_mid_sec': 270,
        'word_count': [520, 780],
        'target_words': 640,
        'scene_count': [10, 15],
        'min_stages': 2,
    },
    'extended_7_9m': {
        'duration_sec': [420, 540],
        'target_mid_sec': 480,
        'word_count': [920, 1360],
        'target_words': 1120,
        'scene_count': [15, 22],
        'min_stages': 3,
    },
}
_DEFAULT_PILOT_CFG = {
    'enabled': True,
    'pilot_id': 'pilot-8-9m-2026-12',
    'duration_sec': [480, 540],
    'target_mid_sec': 510,
    'word_count': [1050, 1380],
    'target_words': 1200,
    'scene_count': [16, 22],
    'min_stages': 3,
    'preferred_themes': ['money-01', 'money-35', 'money-05'],
    'default_theme_id': 'money-01',
    'require_pilot_evaluation': True,
    'min_avd_sec_for_rollout': 240,
}
_DEFAULT_EXTENDED_TOPIC_IDS = frozenset({
    'money-01', 'money-05', 'money-08', 'money-17', 'money-20', 'money-24',
    'money-25', 'money-26', 'money-30', 'money-33', 'money-35', 'money-36',
    'money-37', 'money-40', 'money-51',
})
_THREE_STAGE_OUTLINE = [
    'Setup & Trap',
    'Step-by-Step Math/Simulation',
    'Edge Cases & Decision Rule',
]
_THREE_ACT_OUTLINE = [
    'Act I: Setup & Temptation',
    'Act II: Hidden Math & Turning Point',
    'Act III: Decision Rule & Edge Cases',
]
_TWO_STAGE_OUTLINE = [
    'Setup & Comparison',
    'Break-Even & Takeaway',
]
_STAGE_LABELS = {
    'setup_and_trap': 'ACT I · SETUP & TEMPTATION',
    'math_simulation': 'ACT II · HIDDEN MATH',
    'edge_cases_and_rule': 'ACT III · DECISION RULE',
}
_STAGE_ALIASES = {
    'setup': 'setup_and_trap',
    'trap': 'setup_and_trap',
    'act_1': 'setup_and_trap',
    'act_1_setup_and_temptation': 'setup_and_trap',
    'setup_and_temptation': 'setup_and_trap',
    'setup_and_trap': 'setup_and_trap',
    'setup_trap': 'setup_and_trap',
    'math': 'math_simulation',
    'simulation': 'math_simulation',
    'act_2': 'math_simulation',
    'act_2_hidden_math_and_turning_point': 'math_simulation',
    'hidden_math_and_turning_point': 'math_simulation',
    'math_simulation': 'math_simulation',
    'step_by_step_math': 'math_simulation',
    'edge': 'edge_cases_and_rule',
    'edge_cases': 'edge_cases_and_rule',
    'decision_rule': 'edge_cases_and_rule',
    'act_3': 'edge_cases_and_rule',
    'act_3_decision_rule_and_edge_cases': 'edge_cases_and_rule',
    'decision_rule_and_edge_cases': 'edge_cases_and_rule',
    'edge_cases_and_rule': 'edge_cases_and_rule',
}


def _load_longform_catalog(cfg: dict | None) -> list[dict]:
    catalog_path = Path(((cfg or {}).get('topic') or {}).get('catalog_path', THEME / 'topics.json'))
    if not catalog_path.exists():
        return []
    try:
        rows = json.loads(catalog_path.read_text(encoding='utf-8'))
        return [r for r in rows if isinstance(r, dict) and r.get('id')]
    except (OSError, json.JSONDecodeError):
        return []


def warrants_extended_depth(topic: dict | None, cfg: dict | None = None) -> bool:
    """Return True only when the topic genuinely requires 3+ distinct math/simulation stages."""
    if not isinstance(topic, dict):
        return False
    if topic.get('warrants_extended') is True:
        return True
    if topic.get('warrants_extended') is False:
        return False
    if isinstance(topic.get('depth_stages'), (int, float)) and topic['depth_stages'] >= 3:
        return True
    if isinstance(topic.get('stages'), list) and len(topic['stages']) >= 3:
        return True

    lf_cfg = (cfg or {}).get('longform') or {}
    ext_ids = set(lf_cfg.get('extended_topic_ids') or _DEFAULT_EXTENDED_TOPIC_IDS)
    tid = str(topic.get('id') or '').strip()
    if tid in ext_ids:
        return True
    if tid:
        # Catalogued topics outside extended_topic_ids are tighter comparisons suited to 4-5m.
        return False

    blob = f"{topic.get('idea', '')} {topic.get('title', '')} {topic.get('scenario', '')}".casefold()
    multi_stage_terms = (
        'low-rate loan', 'cash buffer', 'true hourly', 'real hourly', 'commute',
        'renting', 'buying', 'compounding', 'snowball', 'avalanche',
        'deductible', 'marginal rate', 'effective tax',
    )
    return any(term in blob for term in multi_stage_terms)


def _pilot_avd_status(
    history: list[dict],
    pilot_cfg: dict,
    analytics_state: dict | None,
) -> tuple[bool, bool, dict | None]:
    """Return (pilot_published, rollout_unlocked, pilot_record)."""
    pilot_id = str(pilot_cfg.get('pilot_id') or 'pilot-8-9m-2026-12')
    pilot_rec = next(
        (r for r in history if r.get('pilot_id') == pilot_id or r.get('is_pilot_8_9m') is True),
        None,
    )
    if pilot_rec is None:
        return False, False, None

    if not pilot_cfg.get('require_pilot_evaluation', True):
        return True, True, pilot_rec

    min_avd = float(pilot_cfg.get('min_avd_sec_for_rollout', 240.0))
    pilot_vid = str(pilot_rec.get('video_id') or '').strip()
    videos = (analytics_state or {}).get('videos') or []
    matched = next((v for v in videos if v.get('video_id') == pilot_vid), None)
    metrics = matched.get('metrics') if isinstance(matched, dict) else None
    if isinstance(metrics, dict) and metrics.get('averageViewDuration') is not None:
        avd = float(metrics['averageViewDuration'])
        return True, avd >= min_avd, pilot_rec
    return True, False, pilot_rec


def _pick_longform_topic(
    history: list[dict],
    cfg: dict | None,
    *,
    preferred_ids: list[str] | None = None,
    strategy_weights_path: Path = DEFAULT_STRATEGY_WEIGHTS_PATH,
) -> dict:
    catalog = _load_longform_catalog(cfg)
    used_ids = {str(r.get('topic_id') or '').strip() for r in history if r.get('topic_id')}
    used_titles = {str(r.get('title') or '').casefold().strip() for r in history if r.get('title')}
    if preferred_ids:
        for tid in preferred_ids:
            match = next((row for row in catalog if row.get('id') == tid and tid not in used_ids), None)
            if match is not None:
                return {**match, 'topic_pillar': infer_topic_pillar(match['id'], match.get('bucket', ''), match.get('idea', ''))}
        first_pref = next((row for row in catalog if row.get('id') == preferred_ids[0]), None)
        if first_pref is not None:
            return {**first_pref, 'topic_pillar': infer_topic_pillar(first_pref['id'], first_pref.get('bucket', ''), first_pref.get('idea', ''))}

    if not catalog:
        return {
            'id': 'money-01',
            'bucket': 'Contrarian Debt & Rate Math',
            'idea': 'Paying Off a Low-Rate Loan vs. Investing/Cash Buffer',
            'topic_pillar': 'savings_vs_investing',
        }

    candidates = [r for r in catalog if r['id'] not in used_ids and r.get('idea', '').casefold() not in used_titles] or catalog
    weights_map = load_strategy_weights(strategy_weights_path).get('weights', {}).get('topic_pillar', {})
    scored = sorted(
        candidates,
        key=lambda row: float(weights_map.get(infer_topic_pillar(row['id'], row.get('bucket', ''), row.get('idea', '')), WEIGHT_FLOOR)),
        reverse=True,
    )
    chosen = scored[0]
    return {
        **chosen,
        'topic_pillar': infer_topic_pillar(chosen['id'], chosen.get('bucket', ''), chosen.get('idea', '')),
    }


def plan_longform_episode(
    history: list[dict],
    cfg: dict | None,
    analytics_state: dict | None = None,
    *,
    topic_candidate: dict | None = None,
    strategy_weights_path: Path = DEFAULT_STRATEGY_WEIGHTS_PATH,
) -> dict:
    """Resolve duration tier (4-5m tight, 7-9m multi-stage, or single 8-9m pilot) without padding."""
    lf_cfg = (cfg or {}).get('longform') or {}
    tiers = lf_cfg.get('tiers') or _DEFAULT_LONGFORM_TIERS
    pilot_cfg = {**_DEFAULT_PILOT_CFG, **(lf_cfg.get('pilot_8_9m') or {})}

    pilot_published, rollout_unlocked, _ = _pilot_avd_status(history, pilot_cfg, analytics_state)
    if lf_cfg.get('rollout_approved') is True:
        rollout_unlocked = True

    if pilot_cfg.get('enabled', True) and not pilot_published:
        preferred = list(pilot_cfg.get('preferred_themes') or _DEFAULT_PILOT_CFG['preferred_themes'])
        topic = topic_candidate or _pick_longform_topic(
            history, cfg, preferred_ids=preferred, strategy_weights_path=strategy_weights_path,
        )
        return {
            'duration_tier': 'pilot_8_9m',
            'is_pilot': True,
            'pilot_id': str(pilot_cfg['pilot_id']),
            'duration_sec': list(pilot_cfg.get('duration_sec', [480, 540])),
            'target_mid_sec': int(pilot_cfg.get('target_mid_sec', 510)),
            'word_count': list(pilot_cfg.get('word_count', [1050, 1380])),
            'target_words': int(pilot_cfg.get('target_words', 1200)),
            'scene_count': list(pilot_cfg.get('scene_count', [16, 22])),
            'min_stages': int(pilot_cfg.get('min_stages', 3)),
            'stages': list(_THREE_STAGE_OUTLINE),
            'acts': list(_THREE_ACT_OUTLINE),
            'topic': topic,
            'rollout_gate': 'active_8_9m_pilot',
        }

    topic = topic_candidate or _pick_longform_topic(history, cfg, strategy_weights_path=strategy_weights_path)
    if rollout_unlocked and warrants_extended_depth(topic, cfg):
        tier = tiers.get('extended_7_9m') or _DEFAULT_LONGFORM_TIERS['extended_7_9m']
        return {
            'duration_tier': 'extended_7_9m',
            'is_pilot': False,
            'pilot_id': '',
            'duration_sec': list(tier.get('duration_sec', [420, 540])),
            'target_mid_sec': int(tier.get('target_mid_sec', 480)),
            'word_count': list(tier.get('word_count', [920, 1360])),
            'target_words': int(tier.get('target_words', 1120)),
            'scene_count': list(tier.get('scene_count', [15, 22])),
            'min_stages': int(tier.get('min_stages', 3)),
            'stages': list(_THREE_STAGE_OUTLINE),
            'acts': list(_THREE_ACT_OUTLINE),
            'topic': topic,
            'rollout_gate': 'extended_3plus_stages',
        }

    std = tiers.get('standard_4_5m') or _DEFAULT_LONGFORM_TIERS['standard_4_5m']
    gate_status = 'awaiting_pilot_avd_evaluation' if (pilot_published and not rollout_unlocked) else 'tight_topic_4_5m'
    return {
        'duration_tier': 'standard_4_5m',
        'is_pilot': False,
        'pilot_id': '',
        'duration_sec': list(std.get('duration_sec', [240, 300])),
        'target_mid_sec': int(std.get('target_mid_sec', 270)),
        'word_count': list(std.get('word_count', [520, 780])),
        'target_words': int(std.get('target_words', 640)),
        'scene_count': list(std.get('scene_count', [10, 15])),
        'min_stages': int(std.get('min_stages', 2)),
        'stages': list(_TWO_STAGE_OUTLINE),
        'acts': list(_THREE_ACT_OUTLINE),
        'topic': topic,
        'rollout_gate': gate_status,
    }


def _normalize_stage_name(raw: str | None) -> str:
    key = re.sub(r'[^a-z0-9]+', '_', str(raw or '').strip().casefold()).strip('_')
    return _STAGE_ALIASES.get(key, key)


def _content_tokens(text: str) -> set[str]:
    return {w for w in re.findall(r'[a-z0-9]+', (text or '').casefold()) if len(w) >= 4}


def validate_longform_episode(episode: dict, plan: dict, history: list[dict]) -> str:
    """Validate long-form schema, depth-gated stages, anti-padding uniqueness, and packaging rules."""
    if not isinstance(episode, dict):
        return 'Episode must be a JSON object.'
    scenes = episode.get('scenes')
    min_sc, max_sc = plan['scene_count']
    if not isinstance(scenes, list) or not min_sc <= len(scenes) <= max_sc:
        return f'Expected {min_sc}-{max_sc} scenes for {plan["duration_tier"]}.'

    for idx, s in enumerate(scenes):
        if not isinstance(s, dict):
            return f'Scene {idx} must be an object.'
        if not all(isinstance(s.get(k), str) and s[k].strip() for k in ('heading', 'evidence', 'spoken_text')):
            return f'Scene {idx} requires non-empty heading, evidence, and spoken_text.'
        if len(s['heading']) > 28 or len(s['evidence']) > 42:
            return f'Scene {idx} exceeds heading (28) or evidence (42) char limit.'
        sc_words = len(s['spoken_text'].split())
        if not 15 <= sc_words <= 115:
            return f'Scene {idx} has {sc_words} words (keep each scene 15-115 words with zero filler).'

    if not all(isinstance(episode.get(k), str) and episode[k].strip() for k in ('title', 'description')):
        return 'Missing non-empty title or description.'
    if not isinstance(episode.get('tags'), list) or not episode['tags'] or not all(isinstance(t, str) and t.strip() for t in episode['tags']):
        return 'Provide non-empty tags list.'
    if episode['title'].casefold() in {str(r.get('title', '')).casefold() for r in history}:
        return 'Episode title duplicates an existing release.'

    min_w, max_w = plan['word_count']
    total_words = sum(len(s['spoken_text'].split()) for s in scenes)
    if not min_w <= total_words <= max_w:
        return f'Total spoken words {total_words} outside {min_w}-{max_w} for {plan["duration_tier"]}.'

    # Anti-padding guardrail: reject duplicate headings or repetitive scenes.
    headings_seen: set[str] = set()
    scene_token_sets: list[set[str]] = []
    for idx, s in enumerate(scenes):
        h_key = s['heading'].strip().casefold()
        if h_key in headings_seen:
            return f'Duplicate scene heading {s["heading"]!r} suggests padded repetition.'
        headings_seen.add(h_key)
        toks = _content_tokens(s['spoken_text'])
        for prev_idx, prev_toks in enumerate(scene_token_sets):
            if toks and prev_toks:
                sim = len(toks & prev_toks) / len(toks | prev_toks)
                if sim >= 0.70:
                    return f'Scene {idx} repeats scene {prev_idx} too closely (anti-padding check).'
        scene_token_sets.append(toks)

    if plan.get('min_stages', 2) >= 3:
        stage_seq = [_normalize_stage_name(s.get('stage')) for s in scenes if s.get('stage')]
        distinct_stages = list(dict.fromkeys(st for st in stage_seq if st))
        if len(distinct_stages) < 3:
            ep_stages = [s for s in (episode.get('stages') or []) if isinstance(s, str) and s.strip()]
            if len(set(ep_stages)) < 3:
                return 'Extended 7-9m / 8-9m pilot requires at least 3 distinct stages across scenes.'
        else:
            stage_counts = {st: stage_seq.count(st) for st in distinct_stages}
            if min(stage_counts.values()) < 2:
                return 'Each of the 3 stages in extended/pilot mode needs at least 2 worked scenes.'

    if episode.get('thumbnail_text') is not None:
        t_text = episode.get('thumbnail_text')
        if not isinstance(t_text, str) or not 1 <= len(t_text.strip()) <= 28:
            return 'Provide thumbnail_text of at most 28 characters.'
        if has_banned_meta_label(t_text):
            return 'Remove banned meta-labels from thumbnail_text.'

    full_text = ' '.join(
        [episode['title'], episode['description'], str(episode.get('thumbnail_text') or '')]
        + [f"{s['heading']} {s['evidence']} {s['spoken_text']}" for s in scenes]
    )
    packaging_error = validate_packaging(
        episode['title'],
        scenes[0]['spoken_text'],
        scenes[-1]['spoken_text'],
        full_text,
        require_hook_numbers=True,
        video_format='long',
    )
    if packaging_error:
        return packaging_error
    return ''


def draft(history, cfg, models, pacing_feedback="", *, plan=None, analytics_state=None):
    if not history:
        rows = json.loads((THEME / 'shipping_pilot/scenes.json').read_text(encoding='utf-8-sig'))
        return dict(
            title='Would You Spend $14 to Save $6 on Shipping?',
            description='Finley compares two receipts and finds the eight-dollar turning point.',
            tags=['free shipping', 'checkout math', 'Finley'],
            duration_tier='shipping_pilot',
            scenes=[dict(heading=h, evidence=e, spoken_text=s) for h, e, s in rows],
        )
    resolved_plan = plan or plan_longform_episode(history, cfg, analytics_state=analytics_state)
    model = models['agents']['script']
    recent_scripts = load_recent_scripts()
    retention_ctx = load_retention_context()
    tier_brief = (
        f"\nAssigned duration tier: {resolved_plan['duration_tier']} "
        f"(target_words={resolved_plan['target_words']}, word_count={resolved_plan['word_count']}, "
        f"scene_count={resolved_plan['scene_count']}, duration_sec={resolved_plan['duration_sec']}, "
        f"required_stages={resolved_plan['stages']}).\n"
        f"Assigned topic: {json.dumps(resolved_plan['topic'], ensure_ascii=False)}"
    )
    prompt = (
        (THEME / 'longform_prompt.md').read_text(encoding='utf-8')
        + tier_brief
        + '\nRecent episodes: ' + json.dumps([r['title'] for r in history[-40:]])
    )
    if recent_scripts:
        prompt += '\nRecent scripts (avoid duplicating scenarios, opening hooks, or back-to-back key numbers): ' + json.dumps(
            [{'title': r.get('title'), 'hook_line': r.get('hook_line'), 'key_numbers': r.get('key_numbers')} for r in recent_scripts[-8:]],
            ensure_ascii=False,
        )
    if retention_ctx:
        prompt += '\nRetention insights: ' + json.dumps(retention_ctx, ensure_ascii=False)
    prompt += pacing_feedback
    timeout = 150 if resolved_plan['min_stages'] >= 3 else 120
    for _ in range(3):
        episode = generate_json(prompt=prompt, model=model['primary'], fallback_model=model['fallback'], timeout_sec=timeout)
        validation_err = validate_longform_episode(episode, resolved_plan, history)
        if validation_err:
            prompt += '\nCorrect this issue: ' + validation_err
            continue
        review = generate_json(
            prompt=(
                'Independently recalculate every example and verify realistic consumer premises. '
                f"Confirm the script matches {resolved_plan['duration_tier']} ({resolved_plan['stages']}) with ZERO filler or padded recaps. "
                'Approve only accurate educational narration with a concrete numerical sentence-one hook, '
                'pain-point title matching script currency and numbers (never call +50% "doubles"), '
                'no repeated middle arithmetic recaps, no verbal subscribe outros, and one clean takeaway '
                'or single binary-choice ending without stacked CTAs or third-person phrasing. '
                'Return JSON with approved boolean and reason.\n' + json.dumps(episode)
            ),
            model=models['agents']['critic']['primary'], timeout_sec=100,
        )
        if review.get('approved') is True:
            episode['duration_tier'] = resolved_plan['duration_tier']
            episode['pilot_id'] = resolved_plan.get('pilot_id', '')
            episode['is_pilot'] = bool(resolved_plan.get('is_pilot'))
            episode['topic_id'] = resolved_plan['topic'].get('id', '')
            episode['topic_pillar'] = resolved_plan['topic'].get('topic_pillar', '')
            return episode
        prompt += '\nCorrect this issue: ' + str(review.get('reason'))
    raise ValueError('No weekly episode passed review.')


def _lettering(draw, cfg, xy, text, size, width, color, money=False):
    font = fit_font(draw, cfg, text, size, width, mono=money)
    draw.text(xy, text, font=font, fill=color, anchor='lm')


def comparison_receipts(draw, cfg, scene, t, cues):
    left = [('Basket', '$30'), ('Delivery', '$6'), ('Total', '$36')]
    right = [('Basket', '$30'), ('Soap', '$14'), ('Delivery', '$0'), ('Total', '$44')]
    if scene in (8, 10):
        later = 14 if scene == 8 else 8
        left.append(('Both trips', f'${36 + later}'))
        right.append(('Both trips', '$44'))
    for x, title, rows in [(640, 'PAY DELIVERY', left), (1250, 'ADD THE SOAP', right)]:
        is_left = x == 640
        if scene == 4 and not is_left:
            continue
        if scene == 5 and is_left and t < cues['together']:
            continue
        light = draw_editorial_plate(draw, (x, 224, x + 544, 635), surface='light',
                                     radius=16, accent_bar=PALETTE['teal_on_light'])
        draw_tracked_text(draw, (x + 32, 282), title,
                          fit_font(draw, cfg, title, 34, 480),
                          light['text'], tracking=0.05, anchor='lm', uppercase=True)
        draw.line((x + 32, 329, x + 511, 329), fill=light['border'], width=2)
        for j, (label, value) in enumerate(rows):
            age = t - cues.get(label.lower(), 0) if scene in (4, 5) and not (scene == 5 and is_left) else 1.0
            if label == 'Both trips':
                age = t - cues['left_result' if is_left else 'right_result']
            if age <= 0:
                continue
            u = cubic_bezier_ease(age / 0.28)
            y = 368 + j * 56 + round(14 * (1.0 - u))
            val_col = light['number']
            if label in ('Total', 'Both trips'):
                val_col = light['gain'] if (scene == 8 and not is_left) or (scene == 4 and is_left) else light['text']
            _lettering(draw, cfg, (x + 32, y), label, 36, 292, light['muted'])
            draw.text((x + 510, y), value, font=load_mono_font(cfg, 40), anchor='rm', fill=val_col)


def _draw_dynamic_stage(draw, cfg, scene_idx, n_scenes, sub_idx, n_subs, sub_elapsed, s):
    """Render micro-beat progress, act kicker, and animated side-by-side comparison cards for any landscape scene."""
    dark = surface_tokens('dark')
    stage_key = _normalize_stage_name(s.get('stage'))
    stage_kicker = _STAGE_LABELS.get(stage_key, '')
    if stage_kicker:
        draw_tracked_text(draw, (1820, 62), stage_kicker,
                          load_sans_font(cfg, 20), PALETTE['teal'], tracking=0.05, anchor='rm', uppercase=True)
    draw_tracked_text(draw, (1820, 94), f'BEAT {scene_idx + 1:02d}/{n_scenes:02d}',
                      load_mono_font(cfg, 24), dark['number'], tracking=0.05, anchor='rm', uppercase=True)
    seg_w = 48
    start_x = 1820 - n_subs * (seg_w + 8) + 8
    for k in range(n_subs):
        sx = start_x + k * (seg_w + 8)
        fill = PALETTE['teal'] if k <= sub_idx else dark['border']
        draw.rounded_rectangle((sx, 118, sx + seg_w, 126), radius=4, fill=fill)

    evidence = s['evidence'].strip()
    vs_match = re.match(r'^(.+?)\s+(?:versus|vs\.?)\s+(.+)$', evidence, re.IGNORECASE)
    if vs_match:
        left_txt, right_txt = vs_match.group(1).strip(), vs_match.group(2).strip()
        for idx, (cx, label, val) in enumerate(((640, 'OPTION A', left_txt), (1250, 'OPTION B', right_txt))):
            age = sub_elapsed - idx * 0.16
            if age < 0:
                continue
            u = cubic_bezier_ease(age / 0.28)
            dy = round(14 * (1.0 - u))
            draw_editorial_plate(draw, (cx, 250 + dy, cx + 544, 520 + dy), surface='dark',
                                 radius=18, accent_bar=PALETTE['gold'] if idx == 0 else PALETTE['teal'])
            draw_tracked_text(draw, (cx + 32, 304 + dy), label, load_sans_font(cfg, 26),
                              dark['number'] if idx == 0 else dark['accent'],
                              tracking=0.05, anchor='lm', uppercase=True)
            draw.text((cx + 272, 405 + dy), val,
                      font=fit_font(draw, cfg, val, 58, 480, mono=True),
                      fill=dark['text'], anchor='mm')
        return

    if sub_idx > 0 or scene_idx > 0:
        u = cubic_bezier_ease(sub_elapsed / 0.28)
        dy = round(12 * (1.0 - u))
        draw_editorial_plate(draw, (620, 260 + dy, 1820, 410 + dy), surface='dark',
                             radius=18, accent_bar=PALETTE['teal'], accent_side='left')
        draw_tracked_text(draw, (665, 302 + dy), f'KEY TAKEAWAY · {sub_idx + 1}/{n_subs}',
                          load_sans_font(cfg, 22), dark['number'], tracking=0.05, anchor='lm', uppercase=True)
        _lettering(draw, cfg, (665, 360 + dy), evidence, 44, 1110, dark['text'],
                   money=any(ch.isdigit() for ch in evidence))


def _draw_landscape_caption(draw, cfg, chunk, t):
    if not chunk:
        return
    timings = chunk.get('words') or []
    tokens = [w['word'] for w in timings] if timings else chunk.get('text', '').split()
    if not tokens:
        return
    font = load_sans_font(cfg, 40)
    gap = 14
    total_w = sum(draw.textlength(w, font=font) for w in tokens) + gap * max(0, len(tokens) - 1)
    cx = 1220
    x = cx - total_w / 2
    y = 995
    draw_editorial_plate(draw, (round(x - 28), y - 36, round(x + total_w + 28), y + 36),
                         surface='dark', radius=16)
    for word, timing in zip(tokens, timings or [None] * len(tokens)):
        w_len = draw.textlength(word, font=font)
        active = timing and timing['start'] <= t < timing['end']
        color = PALETTE['gold'] if active else PALETTE['light_ink']
        draw.text((x, y), word, font=font, fill=color, anchor='lm')
        x += w_len + gap


def _micro_pose_for_slice(scene_idx, n_scenes, sub_idx, n_subs, base_pose, slice_text=''):
    lower = slice_text.lower()
    if any(w in lower for w in ('wait', 'trap', 'extra', 'empty', 'cost', 'lost', 'backfire')):
        return 'stressed'
    if scene_idx == 0 and sub_idx == 0:
        return 'neutral'
    if scene_idx == n_scenes - 1 and sub_idx == n_subs - 1:
        return 'confident'
    cycle = ['looking_right', 'explaining', 'pointing_right', 'confident']
    return cycle[(scene_idx + sub_idx) % len(cycle)] if sub_idx > 0 else base_pose


def _format_timestamp(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    mins, secs = divmod(total, 60)
    return f'{mins}:{secs:02d}'


def build_chapters(scenes: list[dict], durations_sec: list[float]) -> list[dict]:
    """Build YouTube chapter markers starting at 0:00 across the 3-act case study."""
    if not scenes or not durations_sec or len(scenes) != len(durations_sec):
        return []
    act_titles = {
        'setup_and_trap': 'Act I: Setup & Temptation',
        'math_simulation': 'Act II: Hidden Math & Turning Point',
        'edge_cases_and_rule': 'Act III: Decision Rule & Edge Cases',
    }
    chapters: list[dict] = []
    cursor = 0.0
    last_stage = None
    for idx, (scene, dur) in enumerate(zip(scenes, durations_sec)):
        norm_stage = _normalize_stage_name(scene.get('stage'))
        heading = strip_banned_meta_labels(str(scene.get('heading') or f'Part {idx + 1}')).strip()
        if idx == 0:
            label = f"{act_titles.get(norm_stage, 'Act I: Setup & Temptation')} — {heading}" if heading else act_titles.get(norm_stage, 'Introduction')
            chapters.append({'start_sec': 0.0, 'timestamp': '0:00', 'label': label[:72]})
            last_stage = norm_stage or 'act_1'
        elif norm_stage and norm_stage != last_stage and cursor >= 10.0:
            label = f"{act_titles.get(norm_stage, heading)} — {heading}" if heading else act_titles.get(norm_stage, heading)
            chapters.append({'start_sec': round(cursor, 1), 'timestamp': _format_timestamp(cursor), 'label': label[:72]})
            last_stage = norm_stage
        elif not norm_stage and idx in (len(scenes) // 3, (2 * len(scenes)) // 3) and cursor - chapters[-1]['start_sec'] >= 15.0:
            chapters.append({'start_sec': round(cursor, 1), 'timestamp': _format_timestamp(cursor), 'label': heading[:72]})
        cursor += float(dur)
    return chapters


def render_longform_thumbnail(episode: dict, cfg: dict, out_path: Path) -> Path:
    """Render a 1280x720 high-contrast Margin of Math thumbnail with Finley and zero meta-stamps."""
    w, h = 1280, 720
    canvas = Image.new('RGB', (w, h), '#16202A')
    draw = ImageDraw.Draw(canvas)
    for y in range(h):
        shade = round(22 + 12 * y / h)
        draw.line((0, y, w, y), fill=(shade, shade + 10, shade + 22))

    draw_editorial_plate(draw, (64, 72, 820, 648), surface='light', radius=24, accent_bar=PALETTE['gold'])
    headline = strip_banned_meta_labels(str(episode.get('thumbnail_text') or '').strip())
    if not headline:
        raw_title = strip_banned_meta_labels(str(episode.get('title') or 'Everyday Money Math')).strip()
        headline = ' '.join(raw_title.split()[:5])

    vs_match = re.match(r'^(.+?)\s+(?:vs\.?|versus)\s+(.+)$', headline, re.IGNORECASE)
    draw_tracked_text(draw, (110, 128), '@MARGINOFMATH', load_sans_font(cfg, 24), '#6A655E', tracking=0.08, anchor='lm', uppercase=True)
    if vs_match:
        left_txt = vs_match.group(1).strip()
        right_txt = vs_match.group(2).strip()
        draw_editorial_plate(draw, (108, 190, 776, 360), surface='dark', radius=18, accent_bar=PALETTE['terracotta'])
        draw.text((146, 275), left_txt, font=fit_font(draw, cfg, left_txt, 66, 590, mono=any(c.isdigit() for c in left_txt)), fill='#D97757', anchor='lm')
        draw_editorial_plate(draw, (108, 390, 776, 560), surface='dark', radius=18, accent_bar=PALETTE['teal'])
        draw.text((146, 475), right_txt, font=fit_font(draw, cfg, right_txt, 66, 590, mono=any(c.isdigit() for c in right_txt)), fill='#2A8C82', anchor='lm')
        draw_editorial_plate(draw, (382, 344, 502, 406), surface='dark', radius=16)
        draw.text((442, 375), 'VS', font=load_sans_font(cfg, 34), fill='#E0A938', anchor='mm')
    else:
        words = headline.split()
        mid = max(1, (len(words) + 1) // 2)
        line1 = ' '.join(words[:mid])
        line2 = ' '.join(words[mid:])
        draw.text((110, 270), line1, font=fit_font(draw, cfg, line1, 78, 660), fill='#1F1E1D', anchor='lm')
        if line2:
            draw.text((110, 390), line2, font=fit_font(draw, cfg, line2, 78, 660), fill='#D97757', anchor='lm')
        sub_ev = strip_banned_meta_labels(str((episode.get('scenes') or [{}])[0].get('evidence', ''))).strip()
        if sub_ev:
            draw.text((110, 520), sub_ev, font=fit_font(draw, cfg, sub_ev, 42, 660, mono=True), fill='#1F6E66', anchor='lm')

    tie_hex = (cfg.get('visuals') or {}).get('accent_tie_hex', PALETTE['cobalt'])
    rig = render_finley_rig('confident', 'confident', 1.0, False, 0, fps=24, pose_elapsed=0.6, speech_energy=0.0, tie_hex=tie_hex)
    rig.thumbnail((420, 620), Image.Resampling.LANCZOS)
    canvas.paste(rig, (1240 - rig.width, 720 - rig.height), rig)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format='PNG')
    return out_path


def resolve_weekly_slot(
    now_utc: datetime,
    *,
    explicit_slot: str = 'auto',
    enable_third_slot: bool = False,
) -> str:
    """Resolve weekly long-form publishing slot cleanly across 2/wk (Wed/Sat) or optional 3rd slot."""
    if explicit_slot in ('midweek', 'bonus', 'weekend'):
        return explicit_slot
    day = now_utc.weekday()
    if enable_third_slot and day in (0, 1):
        return 'bonus'
    return 'midweek' if day < 5 else 'weekend'


def render(episode, cfg, models, work, output, pilot, *, duration_range=None, target_mid_sec=None):
    beats = [dict(**s, scene=s['heading'], pose='explaining', camera_motion='steady') for s in episode['scenes']]
    shots = direct(cfg, models, beats, 'landscape')
    clips = []
    timings = []
    ff = ffmpeg_bin()
    for i, s in enumerate(shots):
        source = THEME / 'shipping_pilot' / f'{i}.flac'
        marks = []
        if not pilot or i in (2, 4, 5, 8, 10, 11):
            source = work / f'{i}.mp3'
            marks = asyncio.run(_synth_tts(s['spoken_text'], cfg['audio']['tts_voice'], '-5%', '+0Hz', source))
        raw = subprocess.check_output([ff, '-v', 'error', '-i', str(source), '-ar', '24000', '-ac', '1', '-f', 's16le', '-'])
        pcm = array('h', raw)
        frames = math.ceil(len(pcm) / SAMPLES) + FPS
        pcm.extend([0] * (frames * SAMPLES - len(pcm)))
        clips.append(pcm)
        timings.append(marks)
    low_sec, high_sec = duration_range or ((180, 240) if pilot else (240, 300))
    mid_sec = target_mid_sec or round((low_sec + high_sec) / 2)
    if not low_sec * 24000 <= sum(map(len, clips)) <= high_sec * 24000:
        seconds = sum(map(len, clips)) / 24000
        words = sum(len(s['spoken_text'].split()) for s in shots)
        raise PacingError(
            f'Last narration measured {seconds:.1f}s (expected {low_sec}-{high_sec}s). '
            f'Target about {round(words * mid_sec / max(1.0, seconds))} words, including closing.'
        )
    wav = work / 'voice.wav'
    with wave.open(str(wav), 'wb') as audio:
        audio.setparams((1, 2, 24000, 0, 'NONE', ''))
        for pcm in clips:
            audio.writeframes(pcm.tobytes())
    concat = work / 'weekly-concat.txt'
    concat.write_text("file 'voice.wav'\n", encoding='utf8')
    cues = []
    cursor = 0.0
    for index, clip in enumerate(clips):
        if index in (2, 4, 8):
            cues.append(dict(start=cursor, story_role='escalation' if index == 2 else 'revelation'))
        cursor += len(clip) / 24000
    mixed = work / 'weekly.m4a'
    mix_soundtrack(concat, mixed, '44100', cues, cursor, cfg['audio'].get('sound_design'))
    output.parent.mkdir(parents=True, exist_ok=True)
    args = [ff, '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', '1920x1080',
            '-r', str(FPS), '-i', '-', '-i', str(mixed), '-c:v', 'libx264', '-preset', 'veryfast',
            '-crf', '19', '-pix_fmt', 'yuv420p', '-c:a', 'copy', '-movflags', '+faststart', str(output)]
    clock = 0
    tie_hex = cfg['visuals'].get('accent_tie_hex', PALETTE['cobalt'])
    with subprocess.Popen(args, stdin=subprocess.PIPE) as encoder:
        for i, (s, pcm) in enumerate(zip(shots, clips)):
            scene = i if pilot else (2, 4, 5, 10)[i % 4]
            if pilot and i == 5:
                scene = 4
            bg = set_art(scene, 3)
            marks = timings[i]
            scene_dur = len(pcm) / 24000
            slices = micro_beat_slices(scene_dur, marks)
            chunks = _caption_chunks(s['spoken_text'], marks, 0.0, 0.0, scene_dur,
                                     cfg['audio'].get('caption_pause_sec', 0.24))
            pilot_cues = {name: cue_end(marks, phrase) for name, phrase in {
                'basket': 'basket thirty dollars',
                'delivery': 'delivery zero dollars' if i == 5 else 'delivery six dollars',
                'soap': 'soap fourteen dollars',
                'total': 'total forty four dollars' if i == 5 else 'total thirty six dollars',
                'left_result': 'fifty dollars' if i == 8 else 'both paths land at forty four',
                'right_result': 'nothing for soap' if i == 8 else 'both paths land at forty four',
                'together': 'look at them together',
            }.items()}
            start_bar = bar_cue(marks)
            d = ImageDraw.Draw(bg)
            _lettering(d, cfg, (76, 128), s['heading'], 92, 1280, PALETTE['ink'])
            draw_editorial_plate(d, (620, 680, 1820, 900), surface='dark',
                                 radius=18, accent_bar=PALETTE['gold'])
            revealed = bg.copy()
            _lettering(ImageDraw.Draw(revealed), cfg, (677, 790), s['evidence'], 76, 1090, PALETTE['gold'], True)

            prev_pose = shots[max(0, i - 1)]['pose']
            last_sub = -1
            pose_start_t = 0.0
            base_mark_t = marks[0]['start'] if marks else 0.0
            slice_texts = [
                ' '.join(m['word'] for m in marks if s0 <= (m['start'] - base_mark_t) < s1)
                for s0, s1 in slices
            ]
            for n in range(len(pcm) // SAMPLES):
                t = n / FPS
                sub_idx = next((si for si, (s0, s1) in enumerate(slices) if t < s1 or si == len(slices) - 1), 0)
                if sub_idx != last_sub:
                    if last_sub >= 0:
                        prev_pose = _micro_pose_for_slice(i, len(shots), last_sub, len(slices), s['pose'], slice_texts[last_sub])
                        pose_start_t = slices[sub_idx][0]
                    last_sub = sub_idx
                sub_elapsed = t - slices[sub_idx][0]
                target_pose = _micro_pose_for_slice(i, len(shots), sub_idx, len(slices), s['pose'], slice_texts[sub_idx])

                reveal_at = pilot_cues['total'] if pilot and i in (4, 5) else (0 if i == 0 else 1.0)
                if pilot and i in (8, 10):
                    reveal_at = max(pilot_cues['left_result'], pilot_cues['right_result'])
                frame = (revealed if t >= reveal_at else bg).copy()
                draw = ImageDraw.Draw(frame)
                if pilot and i in (4, 5, 8, 10):
                    comparison_receipts(draw, cfg, i, t, pilot_cues)
                else:
                    _draw_dynamic_stage(draw, cfg, i, len(shots), sub_idx, len(slices), sub_elapsed, s)
                progress_bar(frame, t, start_bar, (710, 445, 1360, 490))
                active_chunk = next((c for c in chunks if c['start'] <= t < c['end']), None)
                _draw_landscape_caption(draw, cfg, active_chunk, t)

                chunk = pcm[n * SAMPLES:(n + 1) * SAMPLES]
                amp = min(1, math.sqrt(sum(x * x for x in chunk) / SAMPLES) / 2700)
                blend = min(1.0, (t - pose_start_t) / 0.34)
                rig = render_finley_rig(
                    prev_pose, target_pose, blend, amp > .05, clock,
                    fps=FPS, pose_elapsed=t - pose_start_t, speech_energy=amp, tie_hex=tie_hex,
                )
                move = cubic_bezier_ease(t / 0.9)
                motion = s.get('camera_motion')
                scale = move if motion == 'zoom_in' else 1.0 - move if motion == 'zoom_out' else 0.0
                height = round(790 + 46 * scale)
                rig.thumbnail((540, height), Image.Resampling.LANCZOS)
                frame.paste(rig, (60, 1010 - rig.height), rig)
                encoder.stdin.write(frame.tobytes())
                clock += 1
        encoder.stdin.close()
        if encoder.wait():
            raise RuntimeError('Video encode failed')
    subprocess.run([ff, '-v', 'error', '-xerror', '-i', str(output), '-f', 'null', '-'], check=True)
    episode['chapters'] = build_chapters(episode.get('scenes') or [], [len(pcm) / 24000 for pcm in clips])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--publish', action='store_true')
    parser.add_argument('--plan-only', action='store_true', help='Print resolved conditional/pilot long-form plan and exit.')
    parser.add_argument('--slot', choices=['auto', 'midweek', 'bonus', 'weekend'], default='auto',
                        help='Target weekly release slot (Wed midweek, Sat weekend, or optional Mon bonus slot).')
    args = parser.parse_args()
    cfg = yaml.safe_load((THEME / 'theme.yaml').read_text(encoding='utf8'))
    models = yaml.safe_load(Path('config/models.yaml').read_text())
    history = json.loads(HISTORY.read_text(encoding='utf8')) if HISTORY.exists() else []
    analytics_state = load_analytics_state(DEFAULT_ANALYTICS_STATE_PATH)
    plan = plan_longform_episode(history, cfg, analytics_state=analytics_state)
    if args.plan_only:
        print(json.dumps(plan, indent=2, ensure_ascii=False))
        return
    now_utc = datetime.now(timezone.utc)
    week = now_utc.strftime('%G-W%V')
    enable_third = bool((cfg.get('longform') or {}).get('cadence', {}).get('enable_third_slot', False))
    slot = resolve_weekly_slot(now_utc, explicit_slot=args.slot, enable_third_slot=enable_third)
    if args.publish and any(r.get('week') == week and r.get('slot', 'weekend') == slot for r in history):
        return
    ingest_youtube_analytics(longform_path=HISTORY)
    with TemporaryDirectory() as td:
        work = Path(td)
        output = (work if args.publish else Path('tmp')) / 'weekly-episode.mp4'
        feedback = ''
        is_shipping_pilot = not history
        duration_range = (180, 240) if is_shipping_pilot else tuple(plan['duration_sec'])
        target_mid = 207 if is_shipping_pilot else plan['target_mid_sec']
        for attempt in range(3):
            episode = draft(history, cfg, models, feedback, plan=plan, analytics_state=analytics_state)
            closing = closing_line(cfg['outro'], ' '.join(s['spoken_text'] for s in episode['scenes']))
            episode['scenes'][-1]['spoken_text'] += ' ' + closing
            try:
                render(
                    episode, cfg, models, work, output, is_shipping_pilot,
                    duration_range=duration_range, target_mid_sec=target_mid,
                )
                if args.publish:
                    record_recent_script(episode, topic=plan.get('topic'), video_format='longform')
                break
            except PacingError as exc:
                if is_shipping_pilot or attempt == 2:
                    raise
                feedback = '\nMeasured pacing correction: ' + str(exc)
        if args.publish:
            from engine.agents.uploader_agent import upload_video
            cfg['publishing']['description_hashtags'] = [
                t for t in cfg['publishing']['description_hashtags'] if t.casefold() != '#shorts'
            ]
            thumb_path = render_longform_thumbnail(episode, cfg, work / 'thumbnail.png')
            record = upload_video(
                output, episode, cfg, video_format='long', topic=plan.get('topic'),
                thumbnail_path=thumb_path,
            )
            history.append(dict(
                **record,
                week=week,
                slot=slot,
                duration_tier=plan['duration_tier'],
                pilot_id=plan.get('pilot_id', ''),
                is_pilot_8_9m=bool(plan.get('is_pilot')),
                topic_id=plan['topic'].get('id', ''),
                stages=plan['stages'],
                target_duration_sec=plan['target_mid_sec'],
                description=episode.get('description', ''),
                tags=episode.get('tags', []),
                chapters=episode.get('chapters', []),
            ))
            HISTORY.write_text(json.dumps(history, indent=2) + '\n', encoding='utf8')


if __name__ == '__main__':
    main()
