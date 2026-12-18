"""Generate and render the weekly landscape edition (1920x1080 @ 24fps)."""
import argparse
import asyncio
from array import array
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
from shutil import copyfile
import subprocess
from tempfile import TemporaryDirectory
import wave

from PIL import Image, ImageDraw
import yaml
from engine.agents.analytics_ingestion import ingest_youtube_analytics
from engine.agents.director_agent import direct
from engine.agents.director_gate import check_spoken_commentary_density
from engine.agents.script_memory import load_recent_scripts, record_recent_script
from engine.agents.script_packaging_rules import (
    _has_concrete_number,
    _normalize_numeric_tokens,
    classify_opening_structure,
    classify_title_pattern,
    has_banned_display_stamp,
    has_banned_meta_label,
    strip_banned_meta_labels,
    validate_description_clean,
    validate_human_voice,
    validate_longform_title,
    validate_opening_variety,
    validate_packaging,
    validate_spoken_cadence,
    validate_title_variety,
    validate_no_unsourced_statistics,
    validate_universal_money_math_purity,
    validate_us_or_neutral_currency,
)
from engine.agents.strategy_store import (
    DEFAULT_ANALYTICS_STATE_PATH,
    DEFAULT_STRATEGY_WEIGHTS_PATH,
    WEIGHT_FLOOR,
    format_learned_rules_prompt,
    infer_topic_pillar,
    load_analytics_state,
    load_strategy_weights,
    select_thumbnail_archetype,
)
from engine.agents.topic_agent import load_retention_context
from engine.llm_client import generate_json
from engine.renderer.audio_mixer import (
    _atempo_filter_chain,
    _caption_chunks,
    _synth_tts,
    mix_soundtrack,
    normalize_wav_48k_stereo,
    PacingError,
    synth_sentence_paced_audio,
    trim_and_pace_segment,
)
from engine.renderer.charts import CHART_TYPES, extract_chart_hero_metric, infer_chart_spec, render_chart_image
from engine.renderer.closing import closing_line
from engine.renderer.compositor import (
    MIN_MOUTH_HOLD_SEC,
    MIN_PAUSE_GAP_SEC,
    MIN_WORD_BRIDGE_GAP_SEC,
    MouthStateHysteresis,
    PIP_REACTION_TO_POSE,
    FrameByteCache,
    SCENE_CROSS_DISSOLVE_FRAMES,
    _composite_rgba_onto,
    _derive_payoff_delta_callout,
    apply_learned_rules_to_cfg,
    assign_longform_framing_modes,
    blend_cross_dissolve,
    build_debounced_speech_windows,
    build_ffmpeg_camera_vf,
    build_libx264_encode_args,
    _chunk_caption_pairs,
    _numeric_value,
    _tick_money_text,
    compile_keyframe_scene_clip,
    compute_finley_glide_motion,
    compute_scene_cross_dissolve_alpha,
    concat_scene_clips_with_audio,
    ease_out_cubic,
    extract_frame_kinematics_telemetry,
    generate_sub_beat_events,
    render_center_stage_kinetic_backdrop,
    render_pip_reaction_badge,
    render_top_act_progress_bar,
    resolve_active_speech_state,
    resolve_spoken_row_weights,
)
from engine.renderer.design_tokens import (
    PALETTE,
    cubic_bezier_ease,
    draw_editorial_plate,
    draw_tabular_text,
    draw_tracked_text,
    ffmpeg_bin,
    fit_font,
    get_palette,
    load_mono_font,
    load_sans_font,
    load_serif_font,
    micro_beat_slices,
    surface_tokens,
    tabular_text_length,
)
from engine.renderer.finley_rig import (
    CENTER as RIG_CENTER,
    FEET_BOT_NORM,
    GROUND_SHADOW_RGBA,
    HEIGHT as RIG_HEIGHT,
    recommended_transition_sec,
    render_finley_rig,
    resolve_inward_pose_name,
)
from engine.renderer.pilot_art import set_art
from engine.renderer.shot_recipes import act_backdrop_colors
from engine.renderer.speech_graphics import bar_cue, cue_end, progress_bar
from engine.renderer.thumbnail import THUMBNAIL_ARCHETYPES, render_thumbnail_archetype, render_thumbnail_variant_kit

THEME = Path('config/themes/money_psychology')
HISTORY = Path('memory/longform.json')
FPS = 60
SAMPLES = 24000 // FPS
# Bounds for the whole-episode narration speed fix-up (1.0 = natural pace).
LONGFORM_ATEMPO_MIN = 0.94
LONGFORM_ATEMPO_MAX = 1.10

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
        'word_count': [1050, 1720],
        'target_words': 1520,
        'scene_count': [15, 22],
        'min_stages': 3,
    },
}
_DEFAULT_PILOT_CFG = {
    'enabled': True,
    'pilot_id': 'pilot-8-9m-2026-12',
    'duration_sec': [480, 540],
    'target_mid_sec': 510,
    'word_count': [1050, 1750],
    'target_words': 1580,
    'scene_count': [16, 22],
    'min_stages': 3,
    'preferred_themes': ['money-01', 'money-35', 'money-05'],
    'default_theme_id': 'money-01',
    'require_pilot_evaluation': False,
    'min_avd_sec_for_rollout': 240,
}
_DEFAULT_COMPACT_TOPIC_IDS = frozenset({'shipping-threshold'})
_CANONICAL_STAGES = ('setup_and_trap', 'math_simulation', 'edge_cases_and_rule')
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
    """Default everyday money topics to 8-9m (3 stages); return False only when <3 stages are explicit."""
    if not isinstance(topic, dict):
        return False
    if topic.get('warrants_extended') is False:
        return False
    if topic.get('warrants_extended') is True:
        return True
    if str(topic.get('duration_tier') or '').strip() == 'standard_4_5m':
        return False
    if isinstance(topic.get('depth_stages'), (int, float)):
        return float(topic['depth_stages']) >= 3
    if isinstance(topic.get('min_stages'), (int, float)):
        return float(topic['min_stages']) >= 3
    if isinstance(topic.get('stages'), list):
        distinct = {str(s).strip().casefold() for s in topic['stages'] if isinstance(s, str) and s.strip()}
        return len(distinct) >= 3

    lf_cfg = (cfg or {}).get('longform') or {}
    compact_ids = set(lf_cfg.get('compact_topic_ids') or _DEFAULT_COMPACT_TOPIC_IDS)
    tid = str(topic.get('id') or '').strip()
    if tid and tid in compact_ids:
        return False
    return True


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

    if not pilot_cfg.get('require_pilot_evaluation', False):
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
    require_three_stages: bool = True,
    strategy_weights_path: Path = DEFAULT_STRATEGY_WEIGHTS_PATH,
) -> dict:
    catalog = _load_longform_catalog(cfg)
    used_ids = {str(r.get('topic_id') or '').strip() for r in history if r.get('topic_id')}
    used_titles = {str(r.get('title') or '').casefold().strip() for r in history if r.get('title')}
    recent_lf = [r for r in load_recent_scripts() if r.get('format') == 'longform'][-8:]
    used_ids.update(str(r.get('topic_id') or '').strip() for r in recent_lf if r.get('topic_id'))
    used_titles.update(str(r.get('title') or '').casefold().strip() for r in recent_lf if r.get('title'))
    if preferred_ids:
        for tid in preferred_ids:
            match = next((row for row in catalog if row.get('id') == tid and tid not in used_ids), None)
            if match is not None:
                return {**match, 'topic_pillar': infer_topic_pillar(match['id'], match.get('bucket', ''), match.get('idea', ''))}

    if not catalog:
        return {
            'id': 'money-01',
            'bucket': 'Contrarian Debt & Rate Math',
            'idea': 'Paying Off a Low-Rate Loan vs. Investing/Cash Buffer',
            'topic_pillar': 'savings_vs_investing',
        }

    candidates = [r for r in catalog if r['id'] not in used_ids and r.get('idea', '').casefold() not in used_titles] or catalog
    if require_three_stages:
        candidates = [r for r in candidates if warrants_extended_depth(r, cfg)] or candidates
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


def _build_tier_plan(
    tier_name: str,
    tiers: dict,
    pilot_cfg: dict,
    topic: dict,
    rollout_gate: str,
) -> dict:
    if tier_name == 'pilot_8_9m':
        return {
            'duration_tier': 'pilot_8_9m',
            'is_pilot': True,
            'pilot_id': str(pilot_cfg.get('pilot_id') or 'pilot-8-9m-2026-12'),
            'duration_sec': list(pilot_cfg.get('duration_sec', [480, 540])),
            'target_mid_sec': int(pilot_cfg.get('target_mid_sec', 510)),
            'word_count': list(pilot_cfg.get('word_count', [1050, 1480])),
            'target_words': int(pilot_cfg.get('target_words', 1330)),
            'scene_count': list(pilot_cfg.get('scene_count', [16, 22])),
            'min_stages': int(pilot_cfg.get('min_stages', 3)),
            'stages': list(_THREE_STAGE_OUTLINE),
            'acts': list(_THREE_ACT_OUTLINE),
            'topic': topic,
            'rollout_gate': rollout_gate,
        }
    if tier_name == 'extended_7_9m':
        ext = tiers.get('extended_7_9m') or _DEFAULT_LONGFORM_TIERS['extended_7_9m']
        return {
            'duration_tier': 'extended_7_9m',
            'is_pilot': False,
            'pilot_id': '',
            'duration_sec': list(ext.get('duration_sec', [420, 540])),
            'target_mid_sec': int(ext.get('target_mid_sec', 480)),
            'word_count': list(ext.get('word_count', [1050, 1450])),
            'target_words': int(ext.get('target_words', 1260)),
            'scene_count': list(ext.get('scene_count', [15, 22])),
            'min_stages': int(ext.get('min_stages', 3)),
            'stages': list(_THREE_STAGE_OUTLINE),
            'acts': list(_THREE_ACT_OUTLINE),
            'topic': topic,
            'rollout_gate': rollout_gate,
        }
    std = tiers.get('standard_4_5m') or _DEFAULT_LONGFORM_TIERS['standard_4_5m']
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
        'rollout_gate': rollout_gate,
    }


def _attach_thumbnail_plan(
    plan: dict,
    history: list[dict],
    strategy_weights_path: Path,
) -> dict:
    last_archetype = next(
        (str(r.get('thumbnail_archetype') or '').strip() for r in reversed(history) if isinstance(r, dict) and r.get('thumbnail_archetype')),
        None,
    )
    arch, variant = select_thumbnail_archetype(
        weights_path=strategy_weights_path,
        exclude_archetype=last_archetype,
    )
    plan['thumbnail_archetype'] = arch
    plan['thumbnail_variant'] = variant
    return plan


def plan_longform_episode(
    history: list[dict],
    cfg: dict | None,
    analytics_state: dict | None = None,
    *,
    topic_candidate: dict | None = None,
    tier: str = 'auto',
    strategy_weights_path: Path = DEFAULT_STRATEGY_WEIGHTS_PATH,
) -> dict:
    """Default to 8-9m (pilot_8_9m / extended_7_9m) for 3-stage stories, falling back to 4-5m only when <3 stages."""
    lf_cfg = (cfg or {}).get('longform') or {}
    tiers = lf_cfg.get('tiers') or _DEFAULT_LONGFORM_TIERS
    pilot_cfg = {**_DEFAULT_PILOT_CFG, **(lf_cfg.get('pilot_8_9m') or {})}
    requested_tier = str(tier or 'auto').strip() or 'auto'

    if requested_tier == 'standard_4_5m':
        topic = topic_candidate or _pick_longform_topic(
            history, cfg, require_three_stages=False, strategy_weights_path=strategy_weights_path,
        )
        return _attach_thumbnail_plan(_build_tier_plan('standard_4_5m', tiers, pilot_cfg, topic, 'explicit_standard_4_5m'), history, strategy_weights_path)

    if requested_tier == 'pilot_8_9m':
        preferred = list(pilot_cfg.get('preferred_themes') or _DEFAULT_PILOT_CFG['preferred_themes'])
        topic = topic_candidate or _pick_longform_topic(
            history, cfg, preferred_ids=preferred, strategy_weights_path=strategy_weights_path,
        )
        return _attach_thumbnail_plan(_build_tier_plan('pilot_8_9m', tiers, pilot_cfg, topic, 'active_8_9m_pilot'), history, strategy_weights_path)

    if requested_tier == 'extended_7_9m':
        topic = topic_candidate or _pick_longform_topic(history, cfg, strategy_weights_path=strategy_weights_path)
        return _attach_thumbnail_plan(_build_tier_plan('extended_7_9m', tiers, pilot_cfg, topic, 'extended_3plus_stages'), history, strategy_weights_path)

    if topic_candidate is not None and not warrants_extended_depth(topic_candidate, cfg):
        return _attach_thumbnail_plan(_build_tier_plan('standard_4_5m', tiers, pilot_cfg, topic_candidate, 'tight_topic_4_5m'), history, strategy_weights_path)

    pilot_published, rollout_unlocked, _ = _pilot_avd_status(history, pilot_cfg, analytics_state)
    if lf_cfg.get('rollout_approved') is True or not pilot_cfg.get('require_pilot_evaluation', False):
        rollout_unlocked = True

    if pilot_cfg.get('enabled', True) and not pilot_published:
        preferred = list(pilot_cfg.get('preferred_themes') or _DEFAULT_PILOT_CFG['preferred_themes'])
        topic = topic_candidate or _pick_longform_topic(
            history, cfg, preferred_ids=preferred, strategy_weights_path=strategy_weights_path,
        )
        if warrants_extended_depth(topic, cfg):
            return _attach_thumbnail_plan(_build_tier_plan('pilot_8_9m', tiers, pilot_cfg, topic, 'active_8_9m_pilot'), history, strategy_weights_path)
        return _attach_thumbnail_plan(_build_tier_plan('standard_4_5m', tiers, pilot_cfg, topic, 'tight_topic_4_5m'), history, strategy_weights_path)

    topic = topic_candidate or _pick_longform_topic(history, cfg, strategy_weights_path=strategy_weights_path)
    if not warrants_extended_depth(topic, cfg):
        return _attach_thumbnail_plan(_build_tier_plan('standard_4_5m', tiers, pilot_cfg, topic, 'tight_topic_4_5m'), history, strategy_weights_path)
    if rollout_unlocked:
        return _attach_thumbnail_plan(_build_tier_plan('extended_7_9m', tiers, pilot_cfg, topic, 'extended_3plus_stages'), history, strategy_weights_path)
    return _attach_thumbnail_plan(_build_tier_plan('standard_4_5m', tiers, pilot_cfg, topic, 'awaiting_pilot_avd_evaluation'), history, strategy_weights_path)


def _normalize_stage_name(raw: str | None) -> str:
    key = re.sub(r'[^a-z0-9]+', '_', str(raw or '').strip().casefold()).strip('_')
    return _STAGE_ALIASES.get(key, key)


_WRAP_UP_SUMMARY_RE = re.compile(
    r'\b(?:'
    r'in\s+summary|to\s+sum\s+up|to\s+summarize|in\s+conclusion|overall|'
    r'bottom\s+line|that\s+(?:is|was)\s+(?:why|the\s+story)|all\s+in\s+all|looking\s+back'
    r')\b',
    re.IGNORECASE,
)
_FORWARD_CURIOSITY_TEASER_RE = re.compile(
    r'\b(?:'
    r'next|upcoming|wait(?:\s+until)?|what\s+(?:if|happens)|how\s+(?:much|many|fast|long)|'
    r'why\s+(?:does|do|did)|whether|does\s+(?:that|it|keeping|paying)|can\s+(?:that|it)|'
    r'until\s+(?:we|you)\s+(?:check|test|see|plug|run)|let(?:\x27s|\s+us)\s+(?:check|test|see|find|run)|'
    r'before\s+(?:assuming|deciding)|flips?\s+next|reveal|turns?\s+on|changes?\s+everything|'
    r'in\s+(?:act|seconds?|the\s+next)'
    r')\b',
    re.IGNORECASE,
)


def _last_sentence(text: str) -> str:
    parts = [p.strip() for p in re.split(r'(?<=[.!?])\s+', (text or '').strip()) if p.strip()]
    return parts[-1] if parts else ''


def validate_act_transition_bridges(scenes: list[dict]) -> str:
    """Ensure Act I and Act II close with a forward numerical curiosity gap resolved early in the next act."""
    act1_idx = [i for i, s in enumerate(scenes) if _normalize_stage_name(s.get('stage')) == 'setup_and_trap']
    act2_idx = [i for i, s in enumerate(scenes) if _normalize_stage_name(s.get('stage')) == 'math_simulation']
    act3_idx = [i for i, s in enumerate(scenes) if _normalize_stage_name(s.get('stage')) == 'edge_cases_and_rule']
    if not (act1_idx and act2_idx and act3_idx):
        return ''

    transitions = (
        ('Act I', scenes[act1_idx[-1]], scenes[act2_idx[0]], 'Act II'),
        ('Act II', scenes[act2_idx[-1]], scenes[act3_idx[0]], 'Act III'),
    )
    for act_name, outgoing, incoming, next_act in transitions:
        final_sent = _last_sentence(str(outgoing.get('spoken_text') or ''))
        if not final_sent:
            return f'{act_name} final scene needs spoken text with a forward numerical teaser.'
        if _WRAP_UP_SUMMARY_RE.search(final_sent):
            return f'{act_name} ends with a wrap-up summary ({final_sent!r}) instead of a forward numerical curiosity gap.'
        if not _has_concrete_number(final_sent):
            return f'{act_name} final sentence must open a concrete numerical curiosity gap for {next_act}, not a wrap-up summary.'
        if not (final_sent.endswith('?') or _FORWARD_CURIOSITY_TEASER_RE.search(final_sent) or '—' in final_sent):
            return f'{act_name} final sentence must contain a forward numerical teaser for {next_act} rather than a static wrap-up.'

        opening_window = ' '.join(str(incoming.get('spoken_text') or '').split()[:30])
        if not _has_concrete_number(opening_window):
            return f'{next_act} opening 10 seconds must resolve {act_name}\'s numerical curiosity gap with concrete numbers.'
        teaser_nums = _normalize_numeric_tokens(final_sent)
        opening_nums = _normalize_numeric_tokens(opening_window)
        if teaser_nums and opening_nums and not (teaser_nums & opening_nums):
            return (
                f'{next_act} opening 10 seconds must address the concrete numerical gap opened at the end of '
                f'{act_name} ({sorted(teaser_nums)} vs {sorted(opening_nums)}).'
            )
    return ''


def _content_tokens(text: str) -> set[str]:
    return {w for w in re.findall(r'[a-z0-9]+', (text or '').casefold()) if len(w) >= 4}


EARNED_MIDVIDEO_IDENTITY_TRIGGER = (
    "If you like seeing the real math before signing anything, subscribe so you don't miss Thursday's breakdown."
)


def validate_longform_ai_slop_and_purity(episode: dict) -> str:
    """Reject robotic AI-slop phrases and bank/country-rule violations in long-form episodes."""
    if not isinstance(episode, dict):
        return 'Episode must be a JSON object.'
    parts = [
        str(episode.get('title') or ''),
        str(episode.get('description') or ''),
        str(episode.get('thumbnail_text') or ''),
    ]
    for s in (episode.get('scenes') or []):
        if isinstance(s, dict):
            parts.extend([str(s.get('heading') or ''), str(s.get('evidence') or ''), str(s.get('spoken_text') or '')])
    blob = ' '.join(p for p in parts if p)
    return (
        validate_human_voice(blob)
        or validate_universal_money_math_purity(blob)
        or validate_no_unsourced_statistics(blob)
    )


def validate_longform_episode(episode: dict, plan: dict, history: list[dict]) -> str:
    """Validate long-form schema, depth-gated stages, anti-padding uniqueness, and packaging rules."""
    if not isinstance(episode, dict):
        return 'Episode must be a JSON object.'
    scenes = episode.get('scenes')
    min_sc, max_sc = plan['scene_count']
    if plan.get('duration_tier') != 'standard_4_5m':
        min_sc = max(min_sc, 12)
    if not isinstance(scenes, list) or not min_sc <= len(scenes) <= max_sc:
        return f'Expected {min_sc}-{max_sc} scenes for {plan["duration_tier"]}.'

    for idx, s in enumerate(scenes):
        if not isinstance(s, dict):
            return f'Scene {idx} must be an object.'
        if not all(isinstance(s.get(k), str) and s[k].strip() for k in ('heading', 'evidence', 'spoken_text')):
            return f'Scene {idx} requires non-empty heading, evidence, and spoken_text.'
        if has_banned_display_stamp(s['heading']) or has_banned_display_stamp(s['evidence']):
            return f'Scene {idx} contains banned meta-labels or ACT/BEAT stamps in heading or evidence.'
        if len(s['heading']) > 28 or len(s['evidence']) > 42:
            return f'Scene {idx} exceeds heading (28) or evidence (42) char limit.'
        sc_words = len(s['spoken_text'].split())
        if not 15 <= sc_words <= 115:
            return f'Scene {idx} has {sc_words} words (keep each scene 15-115 words with zero filler).'

    if not all(isinstance(episode.get(k), str) and episode[k].strip() for k in ('title', 'description')):
        return 'Missing non-empty title or description.'
    if len(episode['title'].strip()) > 58:
        return f'Episode title exceeds 58 characters ({len(episode["title"].strip())} chars); keep Search + Curiosity titles under 58 characters.'
    if title_err := validate_longform_title(episode['title'], require_numbers=(plan.get('min_stages', 2) >= 3)):
        return title_err
    if not isinstance(episode.get('tags'), list) or not episode['tags'] or not all(isinstance(t, str) and t.strip() for t in episode['tags']):
        return 'Provide non-empty tags list.'
    if episode['title'].casefold() in {str(r.get('title', '')).casefold() for r in history}:
        return 'Episode title duplicates an existing release.'
    if uk_scene0_err := validate_us_or_neutral_currency(
        f"{scenes[0].get('heading', '')} {scenes[0].get('evidence', '')} {scenes[0].get('spoken_text', '')[:120]}",
        context='Frame-1 long-form hooks',
    ):
        return uk_scene0_err

    min_w, max_w = plan['word_count']
    if plan.get('duration_tier') != 'standard_4_5m':
        min_w = max(min_w, 950)
    total_words = sum(len(s['spoken_text'].split()) for s in scenes)
    if not min_w <= total_words <= max_w:
        return f'Total spoken words {total_words} outside {min_w}-{max_w} for {plan["duration_tier"]}.'

    # Anti-padding guardrail: reject duplicate headings, duplicate evidence, or repetitive scenes.
    headings_seen: set[str] = set()
    evidence_seen: set[str] = set()
    scene_token_sets: list[set[str]] = []
    for idx, s in enumerate(scenes):
        h_key = s['heading'].strip().casefold()
        if h_key in headings_seen:
            return f'Duplicate scene heading {s["heading"]!r} suggests padded repetition.'
        headings_seen.add(h_key)
        e_key = s['evidence'].strip().casefold()
        if e_key in evidence_seen:
            return f'Duplicate scene evidence {s["evidence"]!r} suggests padded repetition.'
        evidence_seen.add(e_key)
        toks = _content_tokens(s['spoken_text'])
        for prev_idx, prev_toks in enumerate(scene_token_sets):
            if toks and prev_toks:
                sim = len(toks & prev_toks) / len(toks | prev_toks)
                if sim >= 0.70:
                    return f'Scene {idx} repeats scene {prev_idx} too closely (anti-padding check).'
        scene_token_sets.append(toks)

    if plan.get('min_stages', 2) >= 3:
        stage_seq = [_normalize_stage_name(s.get('stage')) for s in scenes]
        if any(not st for st in stage_seq):
            return 'Extended 7-9m / 8-9m pilot requires every scene to declare a stage across Act I -> Act II -> Act III.'
        distinct_stages = list(dict.fromkeys(stage_seq))
        if len(distinct_stages) < 3 or any(st not in _CANONICAL_STAGES for st in distinct_stages):
            return 'Extended 7-9m / 8-9m pilot requires at least 3 distinct stages across scenes (setup_and_trap -> math_simulation -> edge_cases_and_rule).'
        if distinct_stages != list(_CANONICAL_STAGES):
            return 'Scenes must progress in Act I -> Act II -> Act III order (setup_and_trap -> math_simulation -> edge_cases_and_rule).'
        stage_positions = [_CANONICAL_STAGES.index(st) for st in stage_seq]
        if stage_positions != sorted(stage_positions):
            return 'Scenes must progress monotonically from Act I -> Act II -> Act III without jumping backward.'
        stage_counts = {st: stage_seq.count(st) for st in distinct_stages}
        if min(stage_counts.values()) < 2:
            return 'Each of the 3 stages in extended/pilot mode needs at least 2 worked scenes.'
        if bridge_err := validate_act_transition_bridges(scenes):
            return bridge_err

    if episode.get('thumbnail_text') is not None:
        t_text = episode.get('thumbnail_text')
        if not isinstance(t_text, str) or not 1 <= len(t_text.strip()) <= 28:
            return 'Provide thumbnail_text of at most 28 characters.'
        if has_banned_meta_label(t_text):
            return 'Remove banned meta-labels from thumbnail_text.'
        if thumb_uk_err := validate_us_or_neutral_currency(t_text, context='thumbnails'):
            return thumb_uk_err

    if density_issues := check_spoken_commentary_density(episode):
        return density_issues[0]

    if desc_err := validate_description_clean(episode['description'], video_format='long'):
        return desc_err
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


validate_longform = validate_longform_episode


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
    series_ep_num = len(history) + 1
    prev_episodes = [
        {'episode': i + 1, 'title': r.get('title', ''), 'topic_id': r.get('topic_id', '')}
        for i, r in enumerate(history[-4:])
        if isinstance(r, dict) and r.get('title')
    ]
    recent_long_titles = [
        str(r.get('title', '')).strip()
        for r in history[-6:]
        if isinstance(r, dict) and r.get('title')
    ]
    recent_long_hooks = [
        str(r.get('hook_line', '')).strip()
        for r in recent_scripts[-6:]
        if isinstance(r, dict) and r.get('format') == 'longform' and r.get('hook_line')
    ]
    last_title_sig = classify_title_pattern(recent_long_titles[-1]).get('signature', '') if recent_long_titles else ''
    last_open_struct = classify_opening_structure(recent_long_hooks[-1]) if recent_long_hooks else ''
    tier_brief = (
        f"\nAssigned duration tier: {resolved_plan['duration_tier']} "
        f"(target_words={resolved_plan['target_words']}, word_count={resolved_plan['word_count']}, "
        f"scene_count={resolved_plan['scene_count']}, duration_sec={resolved_plan['duration_sec']}, "
        f"required_stages={resolved_plan['stages']}).\n"
        f"Series continuity (Episode #{series_ep_num} of The Margin Audit — @marginofmath Anthology): "
        f"frame this episode as a standalone investigation in The Margin Audit anthology, open scene 0 in media res in 0–3s "
        f"with a counterintuitive real-dollar contradiction and exact numbers (zero channel introductions, greetings, or warm-up filler), "
        f"and close with a bridge to the next episode in The Margin Audit playlist; previous episodes={json.dumps(prev_episodes, ensure_ascii=False)}.\n"
        f"Title & voice requirements: punchy, high-stakes curiosity-gap dollar-math title strictly under 58 characters "
        f"with US '$' or '%' numbers (BAN vague story titles like 'The Stormy Tuesday' or 'A Rainy Day', "
        f"prefer a search question people actually type into YouTube (e.g. 'Is a 0% installment plan really free?', 'How much does a $6 daily coffee really cost?') over a clever phrase, "
        f"avoid passive yes/no question titles like 'Would You...' or 'Should You...', "
        f"NO '£' in title/hook/thumbnail, NO 'X vs Y: The Truth!' or colon-heavy SEO templates); "
        f"write Finley for the ear with natural contractions, crisp spoken clauses (8–15 words average sentence length), "
        f"natural investigative reactions ('Wait—look closely at Year 12.', 'Here is where the math breaks.'), subtle dry wit, and grounded universal everyday details; "
        f"STRICT PURITY: NEVER name specific banks, central banks, financial institutions, or country-specific "
        f"tax/retirement rules (no 401k, IRA, ISA, IRS, HMRC, or local tax codes)—anchor 100% in universal "
        f"behavioral money math (percentage fee drag, age 25 vs. 35 compounding, minimum-payment traps, "
        f"inflation erosion, shrinkflation, subscription creep, financing vs. cash opportunity cost, mental accounting) "
        f"with clean '$' examples; zero AI clichés "
        f"('Furthermore', 'Moreover', 'It is important to note', 'Delve', 'In conclusion', 'Let\\'s dive in', 'Today we are going to', 'In this video', 'In today\\'s video', 'Here\\'s the catch', 'Imagine this', 'Crucially', 'Game-changer', 'Unlock', 'Picture this').\n"
        f"Retention architecture (8–9m Long-Form): plant an explicit curiosity Open Loop in the first 15 seconds, "
        f"end every section with a forward-pulling tension bridge, engineer a dedicated Minute 3:30–4:00 Stakes Escalation "
        f"beat where compounding/opportunity-cost math dramatically widens the dollar gap, insert ONE concise 4-second "
        f"earned mid-video identity-based subscribe trigger immediately after the primary Act 2/3 revelation "
        f"(\"{EARNED_MIDVIDEO_IDENTITY_TRIGGER}\"), and close with a 15-second Binge-Loop End-Screen Bridge framing a "
        f"companion behavioral money math investigation as the next watch (no summary endings, no outro subscribe begging).\n"
        + (
            "Anti-drop chapter bridges (MANDATORY): the final sentence of Act I and Act II MUST open a concrete "
            "numerical curiosity gap (not a wrap-up summary) resolved directly in the first 10 seconds of the next act.\n"
            if resolved_plan['min_stages'] >= 3
            else ''
        )
        + (f"Variety lock: avoid repeating title pattern '{last_title_sig}' or opening structure '{last_open_struct}'.\n" if (last_title_sig or last_open_struct) else '')
        + f"Assigned topic: {json.dumps(resolved_plan['topic'], ensure_ascii=False)}"
    )
    learned_rules_block = format_learned_rules_prompt(max_rules=10)
    prompt = (
        (THEME / 'longform_prompt.md').read_text(encoding='utf-8')
        + (f'\nLearned Edit & Video QA Rules (apply strictly):\n{learned_rules_block}' if learned_rules_block else '')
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
    timeout = 30
    primary_model = 'gemini-3-flash' if os.environ.get('GEMINI_API_KEY') else model['primary']
    fallback_models: list[str] = []
    if os.environ.get('GEMINI_API_KEY'):
        fallback_models.append('gemini-3.8-flash')
    for m_cand in (model.get('primary'), model.get('fallback')):
        if m_cand and m_cand not in ('gemini-4-hydrogen', 'github/meta/llama-3.3-70b-instruct', 'groq/openai/gpt-oss-120b'):
            if m_cand != primary_model and m_cand not in fallback_models:
                fallback_models.append(m_cand)

    best_candidate: dict | None = None
    for _ in range(2):
        try:
            episode = generate_json(prompt=prompt, model=primary_model, fallback_model=fallback_models, timeout_sec=timeout)
        except Exception as exc:
            print(f'[Script] LLM attempt failed ({type(exc).__name__}): {exc}', flush=True)
            break
        if isinstance(episode, dict) and episode.get('scenes'):
            best_candidate = episode
        validation_err = validate_longform_episode(episode, resolved_plan, history)
        if not validation_err:
            ep_scenes = episode.get('scenes') or []
            ep_hook = str(ep_scenes[0].get('spoken_text', '')) if ep_scenes and isinstance(ep_scenes[0], dict) else ''
            validation_err = (
                validate_title_variety(str(episode.get('title') or ''), recent_long_titles)
                or validate_opening_variety(ep_hook, recent_long_hooks)
            )
        if validation_err:
            prompt += '\nCorrect this issue: ' + validation_err
            continue
        return _auto_repair_longform_episode(episode, resolved_plan)
    if best_candidate is not None:
        return _auto_repair_longform_episode(best_candidate, resolved_plan)
    print('[Script] External LLMs unavailable; using deterministic behavioral money math fallback.', flush=True)
    return _builtin_longform_fallback_episode(resolved_plan)


_BANNED_FILLER_PHRASES = (
    'furthermore,', 'furthermore', 'moreover,', 'moreover', 'it is important to note that',
    'it is important to note', 'delve into', 'delve', 'in conclusion,', 'in conclusion',
    "let's dive in", 'today we are going to', 'in this video,', 'in this video',
    "in today's video,", "in today's video", "here's the catch:", "here's the catch",
    'imagine this:', 'imagine this', 'crucially,', 'crucially', 'game-changer',
    'unlock', 'picture this:', 'picture this',
)


def _attach_plan_metadata(episode: dict, resolved_plan: dict) -> dict:
    episode['duration_tier'] = resolved_plan['duration_tier']
    episode['pilot_id'] = resolved_plan.get('pilot_id', '')
    episode['is_pilot'] = bool(resolved_plan.get('is_pilot'))
    episode['topic_id'] = resolved_plan['topic'].get('id', '')
    episode['topic_pillar'] = resolved_plan['topic'].get('topic_pillar', '')
    episode['thumbnail_archetype'] = episode.get('thumbnail_archetype') or resolved_plan.get('thumbnail_archetype', 'split_contrast')
    episode['thumbnail_variant'] = episode.get('thumbnail_variant') or resolved_plan.get('thumbnail_variant', 'split_contrast_v1')
    return episode


def _auto_repair_longform_episode(episode: dict, resolved_plan: dict) -> dict:
    """Deterministically repair soft review/schema issues so draft() never fails."""
    from engine.agents.script_agent import sanitize_universal_money_math_text

    repaired = dict(episode)
    topic = resolved_plan.get('topic') or {}
    vague_title_re = re.compile(r'\b(?:stormy\s+tuesday|stormy\s+living\s+room|rainy\s+day|monday\s+morning|quiet\s+friday)\b', re.I)
    if not repaired.get('title') or vague_title_re.search(str(repaired.get('title') or '')):
        repaired['title'] = str(topic.get('title') or 'Why Paying $14 to Dodge a $6 Fee Costs You $8')[:56]
    repaired['title'] = sanitize_universal_money_math_text(str(repaired['title']))[:56]
    if not repaired.get('description'):
        repaired['description'] = (
            'A real-dollar breakdown of how small threshold fees and impulse add-ons '
            'quietly cost households hundreds of dollars a year.'
        )
    repaired['description'] = sanitize_universal_money_math_text(str(repaired['description']))
    if not isinstance(repaired.get('tags'), list) or not repaired['tags']:
        repaired['tags'] = ['money math', 'household budget', 'hidden fees']
    from engine.renderer.thumbnail import clamp_thumbnail_text

    repaired['thumbnail_text'] = clamp_thumbnail_text(
        str(repaired.get('thumbnail_text') or '$36 vs $44'),
        title=str(repaired.get('title') or ''),
        max_words=3,
    )
    scenes = [dict(s) for s in (repaired.get('scenes') or []) if isinstance(s, dict)]
    if not scenes:
        return _builtin_longform_fallback_episode(resolved_plan)

    default_stages = ('setup_and_trap', 'math_simulation', 'edge_cases_and_rule')
    for idx, scene in enumerate(scenes):
        if not str(scene.get('stage') or '').strip():
            stage_idx = min(2, (idx * 3) // max(1, len(scenes)))
            scene['stage'] = default_stages[stage_idx]
        if not str(scene.get('heading') or '').strip():
            scene['heading'] = f'Scene {idx + 1} Breakdown'
        if not str(scene.get('evidence') or '').strip():
            scene['evidence'] = '$36 vs $44 receipt'
        text = sanitize_universal_money_math_text(str(scene.get('spoken_text') or '').strip())
        for phrase in _BANNED_FILLER_PHRASES:
            text = re.sub(rf'(?i)\b{re.escape(phrase)}\b', '', text)
        text = re.sub(r'\s{2,}', ' ', text).strip(' ,;:-')
        scene['spoken_text'] = text or 'Look at the actual numbers on the receipt.'

    if resolved_plan.get('duration_tier') != 'standard_4_5m':
        total_words = sum(len(str(s.get('spoken_text') or '').split()) for s in scenes)
        if len(scenes) < 12 or total_words < 950:
            fb_scenes = _builtin_longform_fallback_episode(resolved_plan).get('scenes') or []
            seen_headings = {str(s.get('heading') or '').strip().casefold() for s in scenes}
            fb_idx = 0
            while fb_scenes and (len(scenes) < 12 or total_words < 950):
                fb_copy = dict(fb_scenes[fb_idx % len(fb_scenes)])
                fb_idx += 1
                h_key = str(fb_copy.get('heading') or '').strip().casefold()
                if h_key in seen_headings:
                    fb_copy['heading'] = f"{fb_copy.get('heading', 'Scene')[:22]} {len(scenes) + 1}"[:28]
                seen_headings.add(str(fb_copy.get('heading') or '').strip().casefold())
                scenes.append(fb_copy)
                total_words += len(str(fb_copy.get('spoken_text') or '').split())

    # Rebalance beat durations to target range (480-540s for 8-9m long-form).
    min_sec, max_sec = resolved_plan.get('duration_sec') or (480, 540)
    target_total = int((min_sec + max_sec) / 2)
    raw_durs = [float(s.get('duration_sec') or 0) for s in scenes]
    total_dur = sum(raw_durs)
    if total_dur <= 0:
        per_scene = max(10, target_total // len(scenes))
        for s in scenes:
            s['duration_sec'] = per_scene
    elif total_dur < min_sec or total_dur > max_sec:
        scale = target_total / total_dur
        for s, d in zip(scenes, raw_durs):
            s['duration_sec'] = max(8, round(d * scale))

    align_spoken_vs_chart_metrics(scenes)
    repaired['scenes'] = scenes
    return _attach_plan_metadata(repaired, resolved_plan)


_FALLBACK_LONGFORM_PILLARS: tuple[dict, ...] = (
    {
        'pillar': 'fee_drag',
        'title': 'Why "Free Shipping" Costs You $320 a Year',
        'thumb': '$36 vs $44',
        'desc': 'A real-dollar breakdown of how $35 free-shipping thresholds, $99 passes, and 0% split-pay quietly add $560 a year.',
        'tags': ['free shipping trap', 'checkout math', 'hidden fees', 'personal finance'],
        'hook_num': '$44',
        'annual_leak': '$560',
        'base_cost': '$36',
        'trap_cost': '$44',
        'gap': '$8',
    },
    {
        'pillar': 'compounding',
        'title': 'Why Waiting 10 Years Costs You $380,000',
        'thumb': '25 vs 35',
        'desc': 'Starting $300 a month at age 25 versus age 35 at 8% growth costs $380,000 by age 65 even though you only skipped $36,000.',
        'tags': ['compound interest', 'age 25 vs 35', 'investing math', 'personal finance'],
        'hook_num': '$380,000',
        'annual_leak': '$380,000',
        'base_cost': '$144,000',
        'trap_cost': '$108,000',
        'gap': '$36,000',
    },
    {
        'pillar': 'inflation_drag',
        'title': 'Why Idle Cash Quietly Loses $1,400 a Year',
        'thumb': '4% Inflation',
        'desc': 'Leaving $35,000 in zero-yield cash during 4% inflation silently erodes $1,400 of purchasing power every single year.',
        'tags': ['inflation math', 'purchasing power', 'cash drag', 'personal finance'],
        'hook_num': '$1,400',
        'annual_leak': '$14,000',
        'base_cost': '$35,000',
        'trap_cost': '$23,600',
        'gap': '$11,400',
    },
    {
        'pillar': 'subscription_creep',
        'title': 'Why Four $15 Subscriptions Cost $1,440',
        'thumb': '$15 = $720',
        'desc': 'Four quiet $15 monthly renewals drain $720 a year—or $1,440 over two years before you audit your card statement.',
        'tags': ['subscription creep', 'recurring bills', 'budget math', 'personal finance'],
        'hook_num': '$720',
        'annual_leak': '$1,440',
        'base_cost': '$60/mo',
        'trap_cost': '$720/yr',
        'gap': '$660',
    },
    {
        'pillar': 'savings_vs_investing',
        'title': 'Paying a 5% Loan Early Can Cost You $4,300',
        'thumb': '5% vs 8%',
        'desc': 'Rushing extra cash into a 5% loan instead of 8% compounding leaves you $4,300 poorer over 10 years—plus zero cash buffer.',
        'tags': ['debt vs investing', 'opportunity cost', 'apr math', 'personal finance'],
        'hook_num': '$4,300',
        'annual_leak': '$4,300',
        'base_cost': '$16,289',
        'trap_cost': '$21,589',
        'gap': '$5,300',
    },
)


def _builtin_longform_fallback_episode(resolved_plan: dict) -> dict:
    """Deterministic Behavioral Money Math Fallback Generator (12 scenes, ~1150 words, ~508s)."""
    topic = resolved_plan.get('topic') or {}
    seed_src = f"{datetime.now(timezone.utc).strftime('%Y-%m-%d')}|{topic.get('id', '')}|{topic.get('topic_pillar', '')}"
    seed_idx = int(hashlib.md5(seed_src.encode('utf-8')).hexdigest(), 16)
    req_pillar = str(topic.get('topic_pillar') or '').strip()
    tmpl = next((p for p in _FALLBACK_LONGFORM_PILLARS if p['pillar'] == req_pillar), None)
    if tmpl is None:
        tmpl = _FALLBACK_LONGFORM_PILLARS[seed_idx % len(_FALLBACK_LONGFORM_PILLARS)]

    # Build 12 rich, distinct scenes across 3 acts (~95 words per scene -> ~1,140 words -> ~508s at 135 wpm).
    scene_specs = [
        ('setup_and_trap', 'The Sticker Illusion', tmpl['trap_cost'], 'versus_dossier',
         f"You look at {tmpl['base_cost']} on the screen, pause for two seconds, and take the option that looks safer—quietly locking in {tmpl['trap_cost']} instead. "
         f"That tiny {tmpl['gap']} spread looks harmless on a Tuesday afternoon when you're rushing between errands and just want the tab closed. "
         f"Nobody feels {tmpl['gap']} leave their wallet in the moment. Yet over a single budget cycle, that blind spot snowballs into {tmpl['annual_leak']}. "
         f"Before we break the habit, look at the exact receipt line most households skip."),
        ('setup_and_trap', 'Why Small Gaps Hide', tmpl['gap'], 'receipt_autopsy',
         f"Our brains process big one-off bills with alarm bells, while small recurring leaks slip right past our mental guardrails. "
         f"When a checkout prompt asks for {tmpl['gap']} more, it frames the choice against avoiding a penalty rather than counting total cash out. "
         f"You feel smart dodging a fee or locking a low monthly number, even though your net cash balance just dropped by {tmpl['gap']}. "
         f"Multiply that reaction across 12 months and you'll see why budgets feel tight despite steady income. What happens when we track 40 decisions in a row?"),
        ('setup_and_trap', 'The Forty-Trip Multiplier', tmpl['annual_leak'], 'fee_waterfall_chart',
         f"One {tmpl['gap']} detour is coffee money; forty detours is a car repair fund vanishing in slow motion. "
         f"Let's trace the real household ledger across a full calendar year with clean dollar math. "
         f"Every time you pad an order, delay compounding by a month, or leave cash parked below inflation, you pay an invisible surcharge. "
         f"At the end of Year 1, the spreadsheet shows {tmpl['annual_leak']} missing without a single luxury purchase to show for it. "
         f"Wait—how does that gap look when we project it over 10 full years?"),
        ('setup_and_trap', 'The Break-Even Trap', tmpl['base_cost'], 'bar_comparison',
         f"Companies design threshold tiers and annual passes around the exact break-even point where average buyers overpay. "
         f"Take a $99 annual delivery pass against a $6 fee: you need 17 orders just to break even on paper. "
         f"Once you pay the $99 upfront, sunk-cost psychology pushes you to order twice as often just to feel like you won. "
         f"Twenty-four extra orders with a 15% impulse markup quietly add $126 in spend you never planned. "
         f"That's the Act 1 trap—now let's run the Act 2 compounding autopsy to see the true 10-year cost."),
        ('math_simulation', 'Year One Cash Drain', tmpl['annual_leak'], 'compound_area_curve',
         f"Here's where the math breaks wide open in Act 2. Suppose you redirect that {tmpl['annual_leak']} leak into a simple 8% compounding bucket instead of losing it to friction. "
         f"In Year 1 alone, the direct difference is {tmpl['annual_leak']}, which barely raises an eyebrow at dinner. "
         f"By Year 5, compounded growth turns annual savings into serious momentum because every saved dollar starts earning its own return. "
         f"Notice how the gap between the two paths isn't linear—it bends upward every twelve months. Let's zoom in on Year 10."),
        ('math_simulation', 'The Ten-Year Curve', tmpl['hook_num'], 'compound_area_curve',
         f"Look closely at Year 10 on the curve: steady habits don't just add dollars, they multiply the time those dollars stay invested. "
         f"A 1.5% annual drag on $100,000 looks tiny on a fee sheet—just $1,500 in Year 1. "
         f"Over 25 years at 7% gross growth, that 1.5% drag doesn't cost $37,500; it strips away over $150,000 of your ending balance because lost fees never compound. "
         f"If you enjoy clean behavioral money math without the hype, subscribe so you catch our next breakdown. Wait—what about inflation on idle cash?"),
        ('math_simulation', 'Silent Purchasing Power', '4% drag', 'donut_ring_breakdown',
         f"Even when your bank balance stays flat on paper, 4% annual inflation shrinks what every dollar buys at the grocery store. "
         f"Park $25,000 in a zero-interest checking balance for five years at 4% inflation and the number still reads $25,000. "
         f"Yet in real purchasing power, that stack only buys what $20,548 bought on Day 1—a silent $4,452 haircut. "
         f"You didn't spend a dime, yet you lost nearly a fifth of your basket. Now compare that to splitting a 0% APR checkout button."),
        ('math_simulation', 'Zero-Percent Split Illusion', '+20% cart', 'versus_dossier',
         f"Four payments of $25 feel like $25 to your brain, not a $100 commitment leaving your account. "
         f"Retail studies consistently show split-pay buttons lift average basket size by roughly 20%, turning a $100 planned buy into $120. "
         f"Across 12 purchases a year, that extra $20 per checkout drains $240 out of pocket even at 0% interest. "
         f"Combine threshold padding, split-pay creep, and idle cash drag, and a normal household leaks over $1,000 a year before touching major bills. "
         f"So when does paying a small fee upfront actually win?"),
        ('edge_cases_and_rule', 'When The Fee Wins', '$6 fee', 'milestone_timeline',
         f"Welcome to Act 3, where we stress-test the edge cases so you never follow a blind rule of thumb. "
         f"Paying the $6 shipping fee beats adding $14 of filler soap every time you don't actually need soap this month. "
         f"Your total drops from $44 back to $36, keeping $8 in your pocket with zero clutter under the sink. "
         f"The only time padding the cart wins is when the extra item was already on your weekly list at the same unit price. "
         f"What about paying down debt versus keeping a cash buffer?"),
        ('edge_cases_and_rule', 'Buffer vs Debt Math', '5% vs 8%', 'bar_comparison',
         f"Suppose you hold $5,000 in cash earning 4% while carrying a $5,000 loan at 5%. "
         f"The pure interest spread is only 1%, or $50 a year—less than a dollar a week. "
         f"If you drain your last $5,000 to erase that 5% loan and your car needs a $1,200 repair next Tuesday, you're forced onto a 24% credit card. "
         f"Keeping a three-month emergency buffer protects you from 24% panic debt, making that $50 spread the cheapest insurance you'll ever buy."),
        ('edge_cases_and_rule', 'The Annualized Price Test', '12x rule', 'receipt_autopsy',
         f"Before saying yes to any monthly plan, multiply the bill by 12 and write the annual total on paper. "
         f"A $14.99 renewal sounds like spare change; $179.88 a year makes you check whether you actually opened the app last month. "
         f"Do the same test on unit weight at the store: divide price by 100 grams or per ounce so oversized decoy packages never trick your eye. "
         f"Three seconds of division beats every marketing label on the shelf."),
        ('edge_cases_and_rule', 'The Margin Rule Payoff', tmpl['annual_leak'], 'milestone_timeline',
         f"Here is the single Margin Rule to carry into your week: always price total annual cash out and opportunity cost, never the sticker or monthly teaser. "
         f"Spot one $8 checkout pad, audit one $15 recurring bill, and keep your emergency buffer intact before chasing small rate gaps. "
         f"Those three calm habits reclaim {tmpl['annual_leak']} or more without cutting the things you actually love. "
         f"Next up, watch our breakdown of the $5 coffee myth versus the $480 subscription audit to see where your biggest monthly savings hide."),
    ]
    scenes = []
    per_dur = round(508 / len(scene_specs))
    for idx, (stage, heading, evidence, ctype, text) in enumerate(scene_specs):
        scenes.append({
            'act': 1 if stage == 'setup_and_trap' else (2 if stage == 'math_simulation' else 3),
            'stage': stage,
            'heading': heading,
            'evidence': evidence,
            'chart_type': ctype,
            'duration_sec': per_dur,
            'spoken_text': text,
        })
    align_spoken_vs_chart_metrics(scenes)
    episode = {
        'title': tmpl['title'][:56],
        'thumbnail_text': tmpl['thumb'],
        'description': tmpl['desc'],
        'tags': tmpl['tags'],
        'scenes': scenes,
    }
    return _attach_plan_metadata(episode, resolved_plan)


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


def _draw_landscape_story_backdrop(cfg, stage_key: str = '') -> Image.Image:
    """Render a clean 1920x1080 Warm Editorial Ivory story backdrop with subtle warm floor and glow."""
    w, h = 1920, 1080
    pal = get_palette(cfg)
    role_map = {
        'setup_and_trap': 'escalation',
        'math_simulation': 'revelation',
        'edge_cases_and_rule': 'payoff',
    }
    top_rgb, bot_rgb = act_backdrop_colors(role_map.get(stage_key, ''), pal)
    canvas = Image.new('RGBA', (w, h), (*top_rgb, 255))
    draw = ImageDraw.Draw(canvas, 'RGBA')
    for band in range(0, h, 16):
        ratio = min(1.0, band / max(1, h))
        r = round(top_rgb[0] + (bot_rgb[0] - top_rgb[0]) * ratio)
        g = round(top_rgb[1] + (bot_rgb[1] - top_rgb[1]) * ratio)
        b = round(top_rgb[2] + (bot_rgb[2] - top_rgb[2]) * ratio)
        draw.rectangle((0, band, w, band + 16), fill=(r, g, b, 255))

    floor_y = 886  # 82% of 1080px
    draw.rectangle((0, 0, w, h), fill=(244, 241, 234, 255))
    draw.rectangle((0, floor_y, w, h), fill=pal['surface'])
    draw.line((0, floor_y, w, floor_y), fill=pal['border'], width=1)
    # Subtle neutral ledger/grid background line-art (12% contrast, zero grocery bleed)
    line_col = '#E5E0D5'
    for gy in range(220, floor_y, 160):
        draw.line((96, gy, w - 96, gy), fill=line_col, width=1)
    return canvas.convert('RGB')


def _pick_row_accent(text: str, default_hex: str, pal: dict) -> str:
    low = (text or '').casefold()
    if any(k in low for k in ('card', '24%', '22%', 'trap', 'fee', 'overdraft', 'lost', 'loss', 'alpha', 'cost', 'extra', '$0 cash', '39.9%')):
        return '#C84B31'
    if any(k in low for k in ('cash', 'bravo', 'savings', 'buffer', 'keep', 'safe', '4%')):
        return '#1B6B63'
    return default_hex


def _draw_landscape_row_panel(
    layer_draw: ImageDraw.ImageDraw,
    cfg: dict,
    box: tuple[int, int, int, int],
    *,
    label_txt: str,
    val_num: float | None,
    max_num: float,
    tick_p: float,
    accent_hex: str,
    spot_w: float,
    row_alpha: float,
    target_surface: Image.Image | None = None,
) -> int:
    """Draw one landscape comparison row with chunky 24px pill bar, 46px tabular number, and 0.25s spotlight."""
    tok = surface_tokens('light', cfg)
    x0, y0, x1, y1 = box
    # Subtle 1.02x scale lift for active spoken row; 0.55 pre-speech calm preview, 0.45 dimmed inactive row.
    lift = round(max(0.0, spot_w) * 4.0)
    rx0, ry0, rx1, ry1 = x0 - lift, y0 - lift, x1 + lift, y1 + lift
    row_op = max(0.0, min(1.0, float(row_alpha)))

    pad_r = 8
    row_img = None
    if target_surface is not None and row_op < 0.99:
        rw_px = max(20, (rx1 - rx0) + pad_r * 2)
        rh_px = max(20, (ry1 - ry0) + pad_r * 2)
        row_img = Image.new('RGBA', (rw_px, rh_px), (0, 0, 0, 0))
        d = ImageDraw.Draw(row_img, 'RGBA')
        ox, oy = pad_r - rx0, pad_r - ry0
    else:
        d = layer_draw
        ox, oy = 0, 0

    bx0, by0, bx1, by1 = rx0 + ox, ry0 + oy, rx1 + ox, ry1 + oy
    border_w = 3 if spot_w > 0.55 else 2
    border_col = accent_hex if spot_w > 0.55 else '#D8D3C8'
    panel_fill = tok['bg_alt'] if spot_w <= 0.55 else '#FFFFFF'
    d.rounded_rectangle(
        (bx0, by0, bx1, by1),
        radius=18,
        fill=panel_fill,
        outline=border_col,
        width=border_w,
    )
    has_num = any(ch.isdigit() for ch in label_txt)
    live_txt = _tick_money_text(label_txt, tick_p) if has_num else label_txt
    font = fit_font(d, cfg, label_txt, 46, max(240, (bx1 - bx0) - 96), mono=has_num)
    tx_y = by0 + 54
    if has_num:
        draw_tabular_text(d, (bx0 + 36, tx_y), live_txt, font, tok['text'], anchor='lm')
    else:
        d.text((bx0 + 36, tx_y), live_txt, font=font, fill=tok['text'], anchor='lm')

    # Chunky 24px-tall rounded pill bar (radius=12px)
    bar_x0, bar_x1 = bx0 + 36, bx1 - 36
    bar_y0 = by1 - 52
    bar_h = 24
    d.rounded_rectangle((bar_x0, bar_y0, bar_x1, bar_y0 + bar_h), radius=12, fill='#E6E1D5')
    frac = min(1.0, max(0.18, abs(val_num) / max_num)) if val_num is not None else 0.72
    fill_w = max(24, round((bar_x1 - bar_x0) * cubic_bezier_ease(tick_p) * frac))
    d.rounded_rectangle((bar_x0, bar_y0, bar_x0 + fill_w, bar_y0 + bar_h), radius=12, fill=accent_hex)
    if spot_w > 0.55:
        d.rounded_rectangle((bx0 + 14, by0 + 18, bx0 + 20, by1 - 18), radius=3, fill=accent_hex)

    if row_img is not None and target_surface is not None:
        row_img.putalpha(row_img.getchannel('A').point(lambda v: round(v * row_op)))
        dest_surface = layer_draw._image if isinstance(layer_draw, ImageDraw.ImageDraw) else target_surface
        _composite_rgba_onto(dest_surface, row_img, (rx0 - pad_r, ry0 - pad_r))
    return (ry0 + ry1) // 2


def assign_diverse_chart_types(scenes: list[dict]) -> list[dict]:
    """Assign diverse chart_type values across scenes so no two consecutive scenes repeat."""
    prev_ct = None
    out: list[dict] = []
    for idx, sc in enumerate(scenes):
        item = dict(sc)
        explicit = str(item.get('chart_type') or (item.get('chart') or {}).get('chart_type') or '').strip()
        if explicit in CHART_TYPES and explicit != prev_ct:
            ct = explicit
        else:
            cand = CHART_TYPES[idx % len(CHART_TYPES)]
            if cand == prev_ct:
                cand = CHART_TYPES[(idx + 1) % len(CHART_TYPES)]
            ct = cand
        item['chart_type'] = ct
        if isinstance(item.get('chart'), dict):
            item['chart'] = {**item['chart'], 'chart_type': ct}
        prev_ct = ct
        out.append(item)
    return out


_SPOKEN_TENS = {
    'twenty': 20, 'thirty': 30, 'forty': 40, 'fifty': 50,
    'sixty': 60, 'seventy': 70, 'eighty': 80, 'ninety': 90,
}
_SPOKEN_UNITS = {
    'zero': 0, 'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5,
    'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10,
    'eleven': 11, 'twelve': 12, 'thirteen': 13, 'fourteen': 14, 'fifteen': 15,
    'sixteen': 16, 'seventeen': 17, 'eighteen': 18, 'nineteen': 19,
}


def _parse_spoken_number_words(words: list[str], end_idx: int) -> int | None:
    """Parse up to 4 English number words immediately preceding words[end_idx]."""
    chunk: list[str] = []
    for k in range(max(0, end_idx - 4), end_idx):
        if words[k] in _SPOKEN_UNITS or words[k] in _SPOKEN_TENS or words[k] in ('hundred', 'thousand'):
            chunk.append(words[k])
        else:
            chunk.clear()
    if not chunk:
        return None
    total = 0
    cur = 0
    for w in chunk:
        if w in _SPOKEN_UNITS:
            cur += _SPOKEN_UNITS[w]
        elif w in _SPOKEN_TENS:
            cur += _SPOKEN_TENS[w]
        elif w == 'hundred':
            cur = max(1, cur) * 100
        elif w == 'thousand':
            total += max(1, cur) * 1000
            cur = 0
    return total + cur


def _extract_spoken_hero_metric(spoken_text: str, evidence: str = '') -> str:
    """Extract the primary emphasized percentage or dollar figure from spoken narration or evidence."""
    for src in (spoken_text or '', evidence or ''):
        if m := re.search(r'(\d+(?:\.\d+)?)\s*%', src):
            val = float(m.group(1))
            return f'{int(val)}%' if val.is_integer() else f'{val}%'
        words = re.findall(r'[a-z]+', src.casefold())
        for idx, w in enumerate(words):
            if w == 'percent' and idx >= 1:
                parsed = _parse_spoken_number_words(words, idx)
                if parsed is not None:
                    return f'{parsed}%'
            if w in ('dollar', 'dollars') and idx >= 1:
                parsed = _parse_spoken_number_words(words, idx)
                if parsed is not None and parsed > 0:
                    return f'${parsed:,}'
        if m_cur := re.search(r'([£$]\s?\d+(?:,\d{3})*(?:\.\d+)?)', src):
            return re.sub(r'\s+', '', m_cur.group(1))
    return ''


def derive_scene_math_model(spoken_text: str, evidence: str = '', heading: str = '') -> dict:
    """Derive Principal %, Interest %, and dollar totals from ONE single-source math dict."""
    blob = f'{spoken_text or ""} {evidence or ""} {heading or ""}'
    pct_vals = [float(x) for x in re.findall(r'(\d+(?:\.\d+)?)\s*%', blob)]
    dollar_vals = [float(x.replace(',', '')) for x in re.findall(r'\$\s*(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)', blob)]
    v0 = dollar_vals[0] if len(dollar_vals) >= 1 else 4000.0
    v1 = dollar_vals[1] if len(dollar_vals) >= 2 else max(160.0, round(v0 * 0.25, 2))
    hero_pct = pct_vals[0] if pct_vals else None
    if hero_pct is not None:
        interest_pct = max(1, min(95, round(hero_pct)))
        principal_pct = max(1, 100 - interest_pct)
        hero_metric = f'{int(hero_pct)}%' if float(hero_pct).is_integer() else f'{hero_pct}%'
    else:
        tot = max(1.0, v0 + v1)
        interest_pct = max(5, min(95, round(min(v0, v1) / tot * 100)))
        principal_pct = 100 - interest_pct
        hero_metric = _extract_spoken_hero_metric(spoken_text, evidence) or f'${round(v0):,}'
    return {
        'principal_val': v0,
        'interest_val': v1,
        'total_val': v0 + v1,
        'principal_pct': principal_pct,
        'interest_pct': interest_pct,
        'hero_metric': hero_metric,
    }


def align_spoken_vs_chart_metrics(scenes_or_beats: list[dict]) -> list[dict]:
    """Align every scene/beat's chart_hero_metric and slice percentages with a single math dict."""
    from engine.agents.video_qa_gate import _normalize_metric_str

    for item in scenes_or_beats:
        if not isinstance(item, dict):
            continue
        spoken = str(item.get('spoken_text') or '')
        ev = str(item.get('evidence') or '')
        heading = str(item.get('heading') or '')
        math_model = derive_scene_math_model(spoken, ev, heading)
        item['_math_model'] = math_model
        spoken_hero = _extract_spoken_hero_metric(spoken, ev) or math_model['hero_metric']
        if not spoken_hero:
            continue
        has_chart_dict = isinstance(item.get('chart'), dict)
        has_chart_type = item.get('chart_type') in CHART_TYPES
        if not (has_chart_dict or has_chart_type):
            continue

        sc_spec = (
            _scene_to_chart_spec(item)
            if (has_chart_type and not has_chart_dict)
            else infer_chart_spec(dict(item['chart']))
        )
        chart_hero = extract_chart_hero_metric(sc_spec)
        if _normalize_metric_str(chart_hero) != _normalize_metric_str(spoken_hero):
            ctype = str(sc_spec.get('chart_type') or 'versus_dossier')
            if ctype == 'donut_ring_breakdown':
                if '%' in spoken_hero:
                    sc_spec['center_value'] = f"{math_model['interest_pct']}%"
                    slices = sc_spec.get('slices')
                    if isinstance(slices, list) and len(slices) >= 2:
                        slices[0]['value'] = math_model['interest_pct']
                        slices[1]['value'] = math_model['principal_pct']
                else:
                    sc_spec['chart_type'] = 'versus_dossier'
                    sc_spec['hero_metric'] = spoken_hero
            else:
                sc_spec['hero_metric'] = spoken_hero
            item['chart'] = sc_spec
            if 'chart_type' in item:
                item['chart_type'] = sc_spec['chart_type']
        item['chart_hero_metric'] = extract_chart_hero_metric(sc_spec) or spoken_hero
    return scenes_or_beats


def _scene_to_chart_spec(s: dict) -> dict:
    """Build a structured chart spec from a longform scene dict synced to spoken hero metrics."""
    if isinstance(s.get('chart'), dict):
        spec = dict(s['chart'])
        if s.get('chart_type'):
            spec.setdefault('chart_type', s['chart_type'])
        return infer_chart_spec(spec)
    ct = str(s.get('chart_type') or 'versus_dossier')
    heading = strip_banned_meta_labels(str(s.get('heading') or 'COST COMPARISON'))
    ev = strip_banned_meta_labels(str(s.get('evidence') or ''))
    spoken = str(s.get('spoken_text') or '')
    math_model = s.get('_math_model') if isinstance(s.get('_math_model'), dict) else derive_scene_math_model(spoken, ev, heading)
    v0 = float(math_model['principal_val'])
    v1 = float(math_model['interest_val'])
    if abs(v0 - v1) < 1.0:
        v1 = max(10.0, round(v0 * 1.25))
    is_month_horizon = ('month' in f'{spoken} {ev}'.casefold() or '/mo' in f'{spoken} {ev}'.casefold()) and 'year' not in f'{spoken} {ev}'.casefold()
    base: dict = {
        'chart_type': ct,
        'title': heading,
        'subtitle': ev[:36],
        'time_unit': 'month' if is_month_horizon else 'year',
    }
    if ct == 'compound_area_curve':
        base['series_a'] = [v0, round(v0 * 1.18), round(v0 * 1.42), round(v0 * 1.75), round(v0 * 2.2)]
        base['series_b'] = [v0, round(v0 * 0.94), round(v0 * 0.88), round(v0 * 0.82), round(v0 * 0.76)]
        base['label_a'] = 'Cash Buffer'
        base['label_b'] = 'Zero Cushion'
    elif ct == 'fee_waterfall_chart':
        base['steps'] = [
            {'label': 'Start', 'delta': max(v0, 1000.0), 'kind': 'start'},
            {'label': 'Interest', 'delta': -abs(v1), 'kind': 'drop'},
            {'label': 'Fees', 'delta': -max(10.0, round(abs(v1) * 0.35)), 'kind': 'drop'},
            {'label': 'Net', 'delta': max(100.0, max(v0, 1000.0) - abs(v1) * 1.35), 'kind': 'net'},
        ]
    elif ct == 'donut_ring_breakdown':
        tot_v = max(1.0, abs(v0) + abs(v1))
        p0 = max(1, min(99, round(abs(v1) / tot_v * 100)))
        p1 = 100 - p0
        primary_lbl = 'Interest' if 'interest' in f'{spoken} {ev}'.casefold() else 'Cost Share'
        base['slices'] = [
            {'label': primary_lbl, 'value': p0, 'color': '#C84B31', 'highlight': True},
            {'label': 'Principal', 'value': p1, 'color': '#1B6B63'},
        ]
        base['center_value'] = f'{p0}%'
        base['center_label'] = primary_lbl
        base['center_color'] = '#C84B31'
    elif ct == 'unit_cost_scatter_plot':
        base['points'] = [
            {'x': 100, 'y': max(2.0, round(v1 * 0.10, 2)), 'label': 'Option A', 'overcharge': False},
            {'x': 200, 'y': max(5.0, round(v1 * 0.32, 2)), 'label': 'Option B', 'overcharge': True},
            {'x': 300, 'y': max(6.0, round(v1 * 0.28, 2)), 'label': 'Benchmark', 'overcharge': False},
        ]
    elif ct == 'receipt_autopsy':
        net_v = round(abs(v0 - v1))
        if net_v in (round(v0), round(v1)):
            net_v = round(v0 + v1)
        base['receipt'] = [
            {'label': heading[:22] or 'Baseline', 'value': f'${round(v0):,}'},
            {'label': 'Interest Cost', 'value': f'${round(v1):,}', 'trap': True},
            {'label': 'Net Difference', 'value': f'${net_v:,}'},
        ]
    else:
        vs_m = re.match(r'^(.+?)\s+(?:versus|vs\.?)\s+(.+)$', ev, re.IGNORECASE)
        tone_a = 'gain' if v0 <= v1 else 'loss'
        tone_b = 'loss' if v0 <= v1 else 'gain'
        if vs_m:
            base['comparison_cards'] = [
                {'tag': 'OPTION A', 'title': vs_m.group(1).strip()[:20], 'result': f'${round(v0):,}', 'tone': tone_a},
                {'tag': 'OPTION B', 'title': vs_m.group(2).strip()[:20], 'result': f'${round(v1):,}', 'tone': tone_b},
            ]
        else:
            base['comparison_cards'] = [
                {'tag': 'OPTION A', 'title': 'Pay Early', 'result': f'${round(v0):,}', 'tone': tone_a},
                {'tag': 'OPTION B', 'title': 'Keep Cash', 'result': f'${round(v1):,}', 'tone': tone_b},
            ]
        base['delta_callout'] = f'${round(abs(v0 - v1)):,} NET DIFFERENCE'
    return base


def _draw_dynamic_stage(
    draw,
    cfg,
    scene_idx,
    n_scenes,
    sub_idx,
    n_subs,
    sub_elapsed,
    s,
    *,
    scene_t: float | None = None,
    marks: list[dict] | None = None,
    offset_y: int = 0,
    card_alpha: float = 1.0,
    centered: bool = False,
    canvas_img: Image.Image | None = None,
    row_target_out: dict | None = None,
    stage_box: tuple[int, int, int, int] | None = None,
):
    """Render balanced 1920x1080 Warm Editorial Ivory stage cards (1120x640 right or 1440 centered) with 0.50s reveal and 0.25s row spotlight."""
    del scene_idx, n_scenes, n_subs
    pal = get_palette(cfg)
    tok = surface_tokens('light', cfg)
    evidence = strip_banned_meta_labels(str(s.get('evidence') or '')).strip()
    if not evidence and not s.get('chart'):
        return
    alpha = max(0.0, min(1.0, float(card_alpha)))
    if alpha <= 0.01:
        return

    if stage_box is not None:
        x0, y0, x1, y1 = stage_box[0], stage_box[1] + int(offset_y), stage_box[2], stage_box[3] + int(offset_y)
    else:
        x0, x1 = (240, 1680) if centered else (680, 1800)  # width = 1440px centered or 1120px right stage
        y0, y1 = 205 + int(offset_y), 845 + int(offset_y)  # height = 640px
    card_cx = (x0 + x1) // 2

    if s.get('chart_type') in CHART_TYPES or isinstance(s.get('chart'), dict):
        anim_t = sub_elapsed if (scene_t is None and sub_idx == 0) else (scene_t if scene_t is not None else 1.0)
        chart_spec = _scene_to_chart_spec(s)
        chart_img = render_chart_image(
            cfg,
            chart_spec,
            max(120, x1 - x0),
            max(120, y1 - y0),
            elapsed=anim_t,
            word_timings=marks,
            current_t=anim_t,
            shot_role=str(s.get('stage') or ''),
        )
        if alpha < 0.99:
            chart_img.putalpha(chart_img.getchannel('A').point(lambda v: round(v * alpha)))
        target_surface = canvas_img or getattr(draw, '_image', None)
        if target_surface is not None:
            _composite_rgba_onto(target_surface, chart_img, (x0, y0))
        if row_target_out is not None:
            row_target_out['card_cx'] = card_cx
            row_target_out['active_row_cy'] = (y0 + y1) // 2
        return

    anim_t = sub_elapsed if (scene_t is None and sub_idx == 0) else (scene_t if scene_t is not None else 1.0)
    # Animate numbers and pill bars ONCE from 0 -> target over 0.50s, then lock permanently at 1.0.
    tick_p = ease_out_cubic(min(1.0, max(0.0, anim_t / 0.50)))

    target_surface = canvas_img or getattr(draw, '_image', None)
    use_layer = target_surface is not None and alpha < 0.99
    if use_layer:
        layer = Image.new('RGBA', target_surface.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(layer, 'RGBA')
    else:
        layer = None
        d = draw

    # Soft ambient drop shadow rgba(26, 26, 26, 0.07)
    shadow_layer = Image.new('RGBA', target_surface.size, (0, 0, 0, 0)) if target_surface is not None else None
    if shadow_layer is not None:
        sd = ImageDraw.Draw(shadow_layer, 'RGBA')
        sd.rounded_rectangle((x0 + 6, y0 + 10, x1 + 6, y1 + 14), radius=24, fill=(26, 26, 26, round(18 * alpha)))
        _composite_rgba_onto(target_surface, shadow_layer)

    d.rounded_rectangle(
        (x0, y0, x1, y1),
        radius=24,
        fill='#FAF9F5',
        outline='#D8D3C8',
        width=2,
    )
    d.rounded_rectangle((x0 + 2, y0 + 20, x0 + 9, y1 - 20), radius=4, fill='#1B6B63')

    pad = 36
    heading_txt = strip_banned_meta_labels(str(s.get('heading') or '')).strip().upper()
    eyebrow = heading_txt[:46] if heading_txt else 'COST COMPARISON'
    draw_tracked_text(d, (x0 + pad, y0 + 38), eyebrow, load_sans_font(cfg, 20), tok['muted'], tracking=0.06, anchor='lm', uppercase=True)
    d.line((x0 + pad, y0 + 68, x1 - pad, y0 + 68), fill='#D8D3C8', width=1)

    vs_match = re.match(r'^(.+?)\s+(?:versus|vs\.?)\s+(.+)$', evidence, re.IGNORECASE)
    eq_match = None if vs_match else (evidence.split('=', 1) if '=' in evidence else None)
    stage_key = str(s.get('stage') or '')

    if vs_match:
        left_txt, right_txt = vs_match.group(1).strip(), vs_match.group(2).strip()
        l_num = _numeric_value(left_txt)
        r_num = _numeric_value(right_txt)
        max_num = max([abs(v) for v in (l_num, r_num) if v is not None], default=1.0) or 1.0
        rw = resolve_spoken_row_weights([left_txt, right_txt], marks, anim_t, shot_role=stage_key)
        spot_ws = rw.get('spot_weights', [0.0, 0.0])
        opacities = rw.get('opacities', [0.55, 0.55])

        r0_box = (x0 + pad, y0 + 92, x1 - pad, y0 + 292)
        r1_box = (x0 + pad, y0 + 318, x1 - pad, y0 + 518)
        col0 = _pick_row_accent(left_txt, '#C84B31', pal)
        col1 = _pick_row_accent(right_txt, '#1B6B63', pal)
        cy0 = _draw_landscape_row_panel(
            d, cfg, r0_box, label_txt=left_txt, val_num=l_num, max_num=max_num,
            tick_p=tick_p, accent_hex=col0, spot_w=spot_ws[0], row_alpha=opacities[0],
            target_surface=target_surface,
        )
        cy1 = _draw_landscape_row_panel(
            d, cfg, r1_box, label_txt=right_txt, val_num=r_num, max_num=max_num,
            tick_p=tick_p, accent_hex=col1, spot_w=spot_ws[1], row_alpha=opacities[1],
            target_surface=target_surface,
        )
        # Bottom editorial context bar filling card balance cleanly
        pill_box = (x0 + pad, y0 + 544, x1 - pad, y0 + 604)
        d.rounded_rectangle(pill_box, radius=14, fill='#F0EEE6', outline='#D8D3C8', width=1)
        d.text(
            ((pill_box[0] + pill_box[2]) // 2, (pill_box[1] + pill_box[3]) // 2),
            strip_banned_meta_labels(evidence),
            font=fit_font(d, cfg, evidence, 24, (pill_box[2] - pill_box[0]) - 40, mono=True),
            fill='#1B6B63',
            anchor='mm',
        )
        w0, w1 = spot_ws[0], spot_ws[1]
        active_cy = round((cy0 * w0 + cy1 * w1) / (w0 + w1)) if (w0 + w1) > 1e-4 else (y0 + y1) // 2
    elif eq_match and any(ch.isdigit() for ch in evidence):
        lhs = eq_match[0].strip()
        rhs = eq_match[1].strip()
        l_num = _numeric_value(lhs)
        r_num = _numeric_value(rhs)
        max_num = max([abs(v) for v in (l_num, r_num) if v is not None], default=1.0) or 1.0
        rw = resolve_spoken_row_weights([lhs, rhs], marks, anim_t, shot_role=stage_key)
        spot_ws = rw.get('spot_weights', [0.0, 0.0])
        opacities = rw.get('opacities', [0.55, 0.55])
        r0_box = (x0 + pad, y0 + 96, x1 - pad, y0 + 286)
        r1_box = (x0 + pad, y0 + 318, x1 - pad, y0 + 518)
        col1 = _pick_row_accent(rhs, '#1B6B63', pal)
        cy0 = _draw_landscape_row_panel(
            d, cfg, r0_box, label_txt=lhs, val_num=l_num, max_num=max_num,
            tick_p=tick_p, accent_hex='#1B6B63', spot_w=spot_ws[0], row_alpha=opacities[0],
            target_surface=target_surface,
        )
        cy1 = _draw_landscape_row_panel(
            d, cfg, r1_box, label_txt=f'= {rhs}', val_num=r_num, max_num=max_num,
            tick_p=tick_p, accent_hex=col1, spot_w=spot_ws[1], row_alpha=opacities[1],
            target_surface=target_surface,
        )
        pill_box = (x0 + pad, y0 + 544, x1 - pad, y0 + 604)
        d.rounded_rectangle(pill_box, radius=14, fill='#F0EEE6', outline='#D8D3C8', width=1)
        d.text(
            ((pill_box[0] + pill_box[2]) // 2, (pill_box[1] + pill_box[3]) // 2),
            'NET HOUSEHOLD IMPACT',
            font=load_sans_font(cfg, 22),
            fill=col1,
            anchor='mm',
        )
        w0, w1 = spot_ws[0], spot_ws[1]
        active_cy = round((cy0 * w0 + cy1 * w1) / (w0 + w1)) if (w0 + w1) > 1e-4 else (y0 + y1) // 2
    else:
        has_num = any(ch.isdigit() for ch in evidence)
        display_ev = _tick_money_text(evidence, tick_p) if has_num else evidence
        main_box = (x0 + pad, y0 + 110, x1 - pad, y0 + 485)
        col = _pick_row_accent(evidence, '#1B6B63', pal)
        d.rounded_rectangle(main_box, radius=20, fill='#FFFFFF', outline=col, width=3)
        font = fit_font(d, cfg, evidence, 54, (main_box[2] - main_box[0]) - 80, mono=has_num)
        text_y = y0 + 245
        if has_num:
            draw_tabular_text(d, (x0 + pad + 40, text_y), display_ev, font, tok['text'], anchor='lm')
        else:
            d.text((x0 + pad + 40, text_y), display_ev, font=font, fill=tok['text'], anchor='lm')
        bar_x0, bar_x1, bar_y = x0 + pad + 40, x1 - pad - 40, y0 + 380
        d.rounded_rectangle((bar_x0, bar_y, bar_x1, bar_y + 24), radius=12, fill='#E6E1D5')
        fill_w = max(24, round((bar_x1 - bar_x0) * cubic_bezier_ease(tick_p)))
        d.rounded_rectangle((bar_x0, bar_y, bar_x0 + fill_w, bar_y + 24), radius=12, fill=col)
        pill_box = (x0 + pad, y0 + 520, x1 - pad, y0 + 596)
        d.rounded_rectangle(pill_box, radius=14, fill='#F0EEE6', outline='#D8D3C8', width=1)
        d.text(
            ((pill_box[0] + pill_box[2]) // 2, (pill_box[1] + pill_box[3]) // 2),
            strip_banned_meta_labels(str(s.get('heading') or '')),
            font=fit_font(d, cfg, str(s.get('heading') or ''), 24, (pill_box[2] - pill_box[0]) - 40),
            fill='#1B6B63',
            anchor='mm',
        )
        active_cy = (main_box[1] + main_box[3]) // 2

    if row_target_out is not None:
        row_target_out['card_cx'] = card_cx
        row_target_out['active_row_cy'] = active_cy

    if use_layer and layer is not None and target_surface is not None:
        layer.putalpha(layer.getchannel('A').point(lambda v: round(v * alpha)))
        _composite_rgba_onto(target_surface, layer)


def _draw_landscape_caption(draw, cfg, chunk, t):
    if not chunk:
        return
    pal = get_palette(cfg)
    dark = surface_tokens('dark', cfg)
    timings = chunk.get('words') or []
    if timings:
        paired = [(strip_banned_meta_labels(tm['word']), tm) for tm in timings]
        paired = [(w, tm) for w, tm in paired if w]
    else:
        cleaned = strip_banned_meta_labels(chunk.get('text', ''))
        paired = [(w, None) for w in cleaned.split() if w]
    if not paired:
        return
    if len(paired) > 3:
        groups = _chunk_caption_pairs(paired)
        chosen = groups[0]
        if timings:
            for grp in groups:
                end_tm = next((tm for _, tm in reversed(grp) if tm), None)
                if end_tm is None or t < end_tm['end']:
                    chosen = grp
                    break
            else:
                chosen = groups[-1]
        paired = chosen

    tokens = [w for w, _ in paired]
    font = load_sans_font(cfg, 36)
    gap = 14
    widths = [tabular_text_length(draw, w, font) for w in tokens]
    total_w = sum(widths) + gap * max(0, len(tokens) - 1)
    canvas_w = getattr(getattr(draw, '_image', None), 'width', 1920) or 1920
    canvas_h = getattr(getattr(draw, '_image', None), 'height', 1080) or 1080
    cx = canvas_w // 2
    x = cx - total_w / 2.0
    y = round(canvas_h * 0.88)
    draw_editorial_plate(draw, (round(x - 28), y - 32, round(x + total_w + 28), y + 32),
                         surface='dark', radius=16, theme_cfg=cfg)

    n_words = len(paired)
    if timings and any(tm is not None for _, tm in paired):
        active_idx = None
        for idx_w, (_, tm) in enumerate(paired):
            if tm and tm['start'] <= t < tm['end']:
                active_idx = idx_w
                break
        if active_idx is None:
            started = [idx_w for idx_w, (_, tm) in enumerate(paired) if tm and tm['start'] <= t]
            active_idx = started[-1] if started else 0
        highlight_upto = min(n_words - 1, max(1, active_idx)) if n_words >= 2 else 0
    else:
        highlight_upto = n_words - 1

    for idx_w, ((word, _), w_len) in enumerate(zip(paired, widths)):
        color = pal['gold'] if idx_w <= highlight_upto else dark['text']
        draw_tabular_text(draw, (x, y), word, font, color, anchor='lm')
        x += w_len + gap


def _micro_pose_for_slice(scene_idx, n_scenes, sub_idx, n_subs, base_pose, slice_text='', *, right_chart: bool = False, center_stage: bool = False):
    if center_stage:
        sym_cycle = ('neutral', 'explaining', 'thinking')
        if scene_idx == 0 and sub_idx == 0:
            return 'neutral'
        lower = slice_text.lower()
        if any(w in lower for w in ('?', 'guess', 'think', 'wonder', 'consider')):
            return 'thinking'
        if base_pose in sym_cycle and sub_idx == 0:
            return base_pose
        return sym_cycle[(scene_idx + sub_idx) % len(sym_cycle)]
    lower = slice_text.lower()
    if any(w in lower for w in ('wait', 'trap', 'extra', 'empty', 'cost', 'lost', 'backfire')):
        return 'stressed_pointing' if right_chart else 'stressed'
    if scene_idx == 0 and sub_idx == 0:
        return 'explaining_chart_right' if right_chart else 'neutral'
    if scene_idx == n_scenes - 1 and sub_idx == n_subs - 1:
        return 'confident'
    if right_chart:
        cycle = ['explaining_chart_right', 'pointing_b', 'explaining', 'confident']
        cand = cycle[(scene_idx + sub_idx) % len(cycle)] if sub_idx > 0 else resolve_inward_pose_name(base_pose, 1)
        return cand if cand in ('explaining_chart_right', 'pointing_b', 'explaining', 'confident', 'stressed_pointing') else 'explaining_chart_right'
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


def render_longform_thumbnail(
    episode: dict,
    cfg: dict,
    out_path: Path,
    *,
    archetype: str | None = None,
    history: list[dict] | None = None,
    sample: bool = False,
) -> Path:
    """Render a signature 1280x720 Margin of Math thumbnail and attach variant metadata."""
    recent = [
        str(r.get('thumbnail_archetype') or '').strip()
        for r in (history or [])[-6:]
        if isinstance(r, dict) and r.get('thumbnail_archetype')
    ] or None
    meta = render_thumbnail_archetype(
        episode, cfg, out_path, archetype=archetype, sample=sample, recent_archetypes=recent,
    )
    episode['thumbnail_archetype'] = meta['archetype']
    episode['thumbnail_variant'] = meta['variant_id']
    episode['thumbnail_headline_tokens'] = meta['headline_tokens']
    episode['mobile_contrast_std'] = meta.get('mobile_contrast_std')
    return Path(meta['thumbnail_path'])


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


def _extract_json_object(raw_text: str) -> dict:
    """Strip Markdown fences, extract outermost {...}, clean trailing commas, and parse JSON."""
    text = str(raw_text or '').strip()
    text = re.sub(r'^```(?:json)?\s*', '', text, flags=re.IGNORECASE | re.MULTILINE)
    text = re.sub(r'\s*```\s*$', '', text, flags=re.MULTILINE)
    start = text.find('{')
    end = text.rfind('}')
    if start != -1 and end != -1 and end > start:
        text = text[start:end + 1]
    text = re.sub(r',\s*([}\]])', r'\1', text)
    return json.loads(text)


def _cap_narration_words(shots: list[dict], max_words: int = 1250) -> None:
    """Cap total spoken_text words across shots to max_words before synthesis."""
    total = sum(len(str(s.get('spoken_text', '')).split()) for s in shots)
    if total <= max_words or total == 0:
        return
    remaining = max_words
    for s in shots:
        words = str(s.get('spoken_text', '')).split()
        if remaining <= 0:
            s['spoken_text'] = ''
        elif len(words) <= remaining:
            remaining -= len(words)
        else:
            s['spoken_text'] = ' '.join(words[:remaining])
            remaining = 0


def _atempo_scale_clips(
    clips: list[array],
    timings: list[list[dict]],
    ratio: float,
    ff: str,
    work: Path,
    samples_per_frame: int,
) -> tuple[list[array], list[list[dict]]]:
    """Apply pitch-preserving FFmpeg atempo scaling to each beat clip and scale word timings."""
    if abs(ratio - 1.0) < 1e-3:
        return clips, timings
    scaled_clips: list[array] = [array('h')] * len(clips)
    scaled_timings: list[list[dict]] = [[] for _ in clips]
    inv_ratio = 1.0 / ratio
    def _scale_one(idx: int, pcm: array) -> tuple[int, array, list[dict]]:
        in_wav = work / f'atempo_in_{idx:02d}.wav'
        with wave.open(str(in_wav), 'wb') as wf:
            wf.setparams((1, 2, 24000, 0, 'NONE', ''))
            wf.writeframes(pcm.tobytes())
        raw = subprocess.check_output(
            [ff, '-v', 'error', '-i', str(in_wav), '-filter:a', _atempo_filter_chain(ratio), '-ar', '24000', '-ac', '1', '-f', 's16le', '-']
        )
        if in_wav.exists():
            in_wav.unlink()
        scaled_pcm = array('h', raw)
        frames = max(1, math.ceil(len(scaled_pcm) / samples_per_frame))
        scaled_pcm.extend([0] * (frames * samples_per_frame - len(scaled_pcm)))
        marks = timings[idx] if idx < len(timings) else []
        scaled_m = [
            {**m, 'start': round(float(m['start']) * inv_ratio, 4), 'end': round(float(m['end']) * inv_ratio, 4)}
            for m in marks
        ]
        return idx, scaled_pcm, scaled_m

    with ThreadPoolExecutor(max_workers=min(4, max(1, len(clips)))) as atempo_pool:
        for idx, s_pcm, s_marks in atempo_pool.map(lambda p: _scale_one(*p), enumerate(clips)):
            scaled_clips[idx] = s_pcm
            scaled_timings[idx] = s_marks
    return scaled_clips, scaled_timings


def render(
    episode,
    cfg,
    models,
    work,
    output,
    pilot,
    *,
    duration_range=None,
    target_mid_sec=None,
    offline_director=False,
    telemetry_path: Path | None = None,
    fps: int | None = None,
):
    apply_learned_rules_to_cfg(cfg)
    eff_fps = int(fps or (cfg.get('visuals') or {}).get('fps') or FPS or 60)
    samples_per_frame = max(1, 24000 // eff_fps)
    raw_scenes = assign_diverse_chart_types(episode['scenes']) if not pilot else episode['scenes']
    if not pilot:
        align_spoken_vs_chart_metrics(raw_scenes)
    beats = [dict(**s, scene=s['heading'], pose='explaining', camera_motion='steady') for s in raw_scenes]
    if offline_director:
        shots = [dict(b, shot_recipe='landscape', transition_sec=0.18) for b in beats]
    else:
        shots = direct(cfg, models, beats, 'landscape')
    _cap_narration_words(shots, max_words=1250)
    if not pilot:
        align_spoken_vs_chart_metrics(shots)
    framing_plan = assign_longform_framing_modes(shots) if not pilot else [{'mode': 'split_stage', 'split_side': 'left', 'pip_reaction': 'thinking_chin'} for _ in shots]
    clips = []
    timings = []
    ff = ffmpeg_bin()
    tempo = float(cfg['audio'].get('longform_pacing_tempo', 1.07))
    inter_sent_pause = float(cfg['audio'].get('inter_sentence_pcm_pause_sec', 0.360))
    breath_frames = max(2, round(inter_sent_pause * eff_fps)) if not pilot else eff_fps
    def _synth_one_scene(i: int, s: dict) -> tuple[int, array, list[dict]]:
        source = THEME / 'shipping_pilot' / f'{i}.flac'
        marks: list[dict] = []
        is_last = (i == len(shots) - 1)
        stage_s = _normalize_stage_name(s.get('stage'))
        scene_pause_after = float(s.get('pause_after_sec') or 0.0)
        if not pilot or i in (2, 4, 5, 8, 10, 11):
            paced_wav = work / f'{i}_paced.wav'
            adj_marks, adj_trim = synth_sentence_paced_audio(
                s['spoken_text'],
                paced_wav,
                voice=cfg['audio']['tts_voice'],
                rate=cfg['audio'].get('tts_rate', '+0%'),
                pitch=cfg['audio'].get('tts_pitch', '+0Hz'),
                work_dir=work,
                prefix=f'lf_{i:02d}',
                lead_pad=0.02,
                tail_pad=0.28 if is_last else 0.02,
                tempo=tempo,
                sample_rate='24000',
                inter_sentence_pause_sec=inter_sent_pause,
                margin_rule_pause_sec=float(cfg['audio'].get('margin_rule_pcm_pause_sec', 0.440)),
                after_margin_rule_pause_sec=float(cfg['audio'].get('after_margin_rule_pcm_pause_sec', 0.400)),
                story_role=stage_s,
                vocal_register_contrast=(not pilot),
                scene_idx=i + 1,
                total_scenes=len(shots),
            )
            source = paced_wav
            marks = [
                {**m, 'start': round(max(0.0, m['start'] - adj_trim), 4), 'end': round(max(0.0, m['end'] - adj_trim), 4)}
                for m in adj_marks
            ]
        raw = subprocess.check_output([ff, '-v', 'error', '-i', str(source), '-ar', '24000', '-ac', '1', '-f', 's16le', '-'])
        pcm = array('h', raw)
        extra_pause_frames = round(scene_pause_after * eff_fps) if (not pilot and scene_pause_after > 0.0 and not is_last) else 0
        pad_frames = 0 if is_last else max(breath_frames, extra_pause_frames)
        frames = math.ceil(len(pcm) / samples_per_frame) + pad_frames
        pcm.extend([0] * (frames * samples_per_frame - len(pcm)))
        return i, pcm, marks

    clips_by_idx: list[array | None] = [None] * len(shots)
    timings_by_idx: list[list[dict] | None] = [None] * len(shots)
    with ThreadPoolExecutor(max_workers=min(4, max(1, len(shots)))) as tts_pool:
        for i_res, pcm_res, marks_res in tts_pool.map(lambda pair: _synth_one_scene(*pair), enumerate(shots)):
            clips_by_idx[i_res] = pcm_res
            timings_by_idx[i_res] = marks_res
    clips = [c for c in clips_by_idx if c is not None]
    timings = [m for m in timings_by_idx if m is not None]
    low_sec, high_sec = duration_range or ((180, 240) if pilot else (240, 300))
    if low_sec == 480 and high_sec == 540:
        low_sec, high_sec = 485, 530
    mid_sec = target_mid_sec or round((low_sec + high_sec) / 2)
    seconds = sum(map(len, clips)) / 24000
    if not low_sec <= seconds <= high_sec:
        target_sec = 508.0 if (high_sec >= 520) else float(mid_sec)
        raw_ratio = seconds / max(1.0, target_sec)
        # Never distort the narrator to hit a runtime: slowed speech (e.g. 0.72x) reads as
        # robotic and drives viewers off. Allow only a gentle nudge and let the episode
        # run a little short or long instead.
        ratio = max(LONGFORM_ATEMPO_MIN, min(LONGFORM_ATEMPO_MAX, raw_ratio))
        print(
            f'[TTS] Master atempo pass: measured {seconds:.1f}s -> target {target_sec:.1f}s '
            f'(wanted atempo={raw_ratio:.3f}, applied {ratio:.3f}).',
            flush=True,
        )
        if abs(ratio - 1.0) >= 0.005:
            clips, timings = _atempo_scale_clips(clips, timings, ratio, ff, work, samples_per_frame)
    for idx_s, pcm_s in enumerate(clips):
        if idx_s < len(shots):
            scaled_dur = round(len(pcm_s) / 24000, 4)
            shots[idx_s]['duration_sec'] = scaled_dur
            if 'duration' in shots[idx_s]:
                shots[idx_s]['duration'] = scaled_dur
    wav = work / 'voice.wav'
    with wave.open(str(wav), 'wb') as audio:
        audio.setparams((1, 2, 24000, 0, 'NONE', ''))
        for pcm in clips:
            audio.writeframes(pcm.tobytes())
    voice_48k = work / 'voice_48k.wav'
    normalize_wav_48k_stereo(wav, voice_48k, min_bytes=1024)
    concat = work / 'weekly-concat.txt'
    concat.write_text("file 'voice_48k.wav'\n", encoding='utf8')
    cues = []
    swell_windows: list[tuple[float, float]] = []
    whoosh_times: list[float] = []
    chime_times: list[float] = []
    cursor = 0.0
    for index, clip in enumerate(clips):
        clip_dur = len(clip) / 24000
        stage_i = _normalize_stage_name(shots[index].get('stage'))
        if index > 0 and framing_plan[index]['mode'] != framing_plan[index - 1]['mode']:
            whoosh_times.append(round(cursor, 3))
        if stage_i == 'math_simulation' or index == len(clips) - 1:
            chime_times.append(round(cursor + 0.15, 3))
        # Collect inter-sentence and inter-scene pause windows for smooth 0.30s ambient swells (never digital zero).
        marks_i = timings[index] if index < len(timings) else []
        for mi in range(len(marks_i) - 1):
            gap_start = float(marks_i[mi]['end'])
            gap_end = float(marks_i[mi + 1]['start'])
            if gap_end - gap_start >= 0.28:
                swell_windows.append((round(cursor + gap_start, 3), round(cursor + gap_end, 3)))
        if marks_i:
            tail_s = float(marks_i[-1]['end'])
            if clip_dur - tail_s >= 0.25:
                swell_windows.append((round(cursor + tail_s, 3), round(cursor + clip_dur, 3)))
        if index in (2, 4, 8):
            cues.append(dict(
                start=cursor,
                end=cursor + clip_dur,
                story_role='escalation' if index == 2 else 'revelation',
            ))
        cursor += clip_dur
    mixed = work / 'weekly.m4a'
    # Narration plays over crisp silence (zero muddy low-frequency synth hum under speech).
    mix_soundtrack(
        concat, mixed, '44100', cues, cursor, False,
        rhythmic_bed_db=-32.0,
        swell_windows=None,
        whoosh_times=None,
        chime_times=None,
        procedural_bed=False,
    )
    # Delete intermediate beat WAVs/MP3s after mixing to save runner disk space.
    for tmp_p in (
        *work.glob('*_paced.wav'),
        *work.glob('lf_*_raw.wav'),
        *work.glob('lf_*_raw.mp3'),
        *work.glob('lf_*_paced.wav'),
        wav,
        voice_48k,
    ):
        if tmp_p.exists():
            try:
                tmp_p.unlink()
            except OSError:
                pass
    print(f'[Render] Long-form audio ready: {cursor:.2f}s across {len(clips)} scenes. Rendering 1080p keyframes...', flush=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    kf_dir = work / 'lf_keyframes'
    kf_dir.mkdir(parents=True, exist_ok=True)
    tie_hex = cfg['visuals'].get('accent_tie_hex', PALETTE['cobalt'])
    pal = get_palette(cfg)
    dark_tok = surface_tokens('dark', cfg)
    telemetry_frames: list[dict] = []
    chart_sync_checks: list[dict] = []
    total_episode_dur = max(1.0, cursor)
    cur_act_stage = ''
    cur_act_start_t = 0.0
    scene_transition_times: list[float] = []
    compile_jobs: list[tuple[int, list[Path], float, Path]] = []
    clock_sec = 0.0
    rig_cache: dict[tuple, Image.Image] = {}

    def _draw_landscape_header_layer(heading_txt: str, alpha_val: float, dy_px: int) -> Image.Image:
        h_layer = Image.new('RGBA', (1920, 1080), (0, 0, 0, 0))
        hd = ImageDraw.Draw(h_layer, 'RGBA')
        # Top-Right Header (x = 31%..95% -> 595..1824, y = 7%..16% -> 76..173)
        hx0, hx1 = 595, 1824
        hcx = (hx0 + hx1) // 2
        hd.rounded_rectangle((hcx - 24, 78 + dy_px, hcx + 24, 82 + dy_px), radius=2, fill='#C84B31')
        hd.text(
            (hcx, 126 + dy_px),
            heading_txt,
            font=fit_font(hd, cfg, heading_txt, 52, hx1 - hx0 - 32, serif=True),
            fill='#16202A',
            anchor='mm',
        )
        hd.line((hx0, 168 + dy_px, hx1, 168 + dy_px), fill=pal['border'], width=1)
        if alpha_val < 0.99:
            h_layer.putalpha(h_layer.getchannel('A').point(lambda v: round(v * alpha_val)))
        return h_layer

    def _stage_box_for_mode(m: str, sp_side: str) -> tuple[int, int, int, int] | None:
        if m == 'fullscreen_data':
            return (140, 195, 1780, 865)
        if m == 'pip_reaction':
            return (140, 195, 1780, 865)
        if m == 'center_stage':
            return None
        # Main Right Stage: x = 31%..95% (595..1824), y = 19%..79% (205..853)
        return (120, 205, 1320, 853) if sp_side == 'right' else (595, 205, 1824, 853)

    # Pad 0.35s clean silence at the end of the final narration clip so the last spoken word is never clipped before outro.
    if not pilot and cursor >= 60.0 and clips:
        clips[-1].extend([0] * int(round(0.35 * 24000)))

    # Merge any trailing < 6.0s scene into the previous scene on full episodes so no 1s flash scene ever occurs.
    if not pilot and cursor >= 60.0:
        while len(shots) >= 2 and (len(clips[-1]) / 24000.0) < 6.0:
            tail_s = shots.pop()
            tail_pcm = clips.pop()
            tail_marks = timings.pop()
            offset_s = len(clips[-1]) / 24000.0
            clips[-1].extend(tail_pcm)
            for m in tail_marks:
                timings[-1].append({**m, 'start': round(float(m['start']) + offset_s, 4), 'end': round(float(m['end']) + offset_s, 4)})
            if tail_s.get('spoken_text'):
                shots[-1]['spoken_text'] = f"{shots[-1].get('spoken_text', '')} {tail_s['spoken_text']}".strip()

    for i, (s, pcm) in enumerate(zip(shots, clips)):
        if i > 0:
            scene_transition_times.append(round(clock_sec, 4))
        stage_key = _normalize_stage_name(s.get('stage'))
        marks = timings[i]
        scene_dur = max(0.2, len(pcm) / 24000)
        slices = micro_beat_slices(scene_dur, marks)
        chunks = _caption_chunks(s['spoken_text'], marks, 0.0, 0.0, scene_dur,
                                 cfg['audio'].get('caption_pause_sec', 0.24))
        heading = strip_banned_meta_labels(s['heading'])
        if stage_key != cur_act_stage:
            cur_act_stage = stage_key
            cur_act_start_t = clock_sec

        if not pilot and (shots[i].get('chart_type') in CHART_TYPES or isinstance(shots[i].get('chart'), dict)):
            sc_spec = _scene_to_chart_spec(shots[i])
            chart_hero = extract_chart_hero_metric(sc_spec)
            spoken_hero = _extract_spoken_hero_metric(str(shots[i].get('spoken_text') or ''), str(shots[i].get('evidence') or ''))
            if chart_hero or spoken_hero:
                chart_sync_checks.append({
                    'scene_idx': i,
                    'chart_type': str(sc_spec.get('chart_type') or ''),
                    'spoken_hero_metric': spoken_hero,
                    'chart_hero_metric': chart_hero,
                })

        if pilot:
            scene = 4 if i == 5 else i
            bg = set_art(scene, 3).copy()
            d = ImageDraw.Draw(bg)
            _lettering(d, cfg, (76, 128), heading, 92, 1280, dark_tok['text'])
            draw_editorial_plate(d, (620, 680, 1820, 900), surface='dark',
                                 radius=18, accent_bar=pal['gold'], theme_cfg=cfg)
            revealed = bg.copy()
            _lettering(ImageDraw.Draw(revealed), cfg, (677, 790), strip_banned_meta_labels(s['evidence']), 76, 1090, dark_tok['number'], True)
            cur_backdrop_rgb = bg
            steady_header_layer = None
        else:
            cur_backdrop_rgb = _draw_landscape_story_backdrop(cfg, stage_key)
            steady_header_layer = _draw_landscape_header_layer(heading, 1.0, 0)
            revealed = cur_backdrop_rgb

        # Enforce unified 1920x1080 Split-Stage layout across EVERY Long-Form scene (Finley left, card right)
        cur_mode = 'split_stage'
        cur_split_side = 'left'
        cur_pip_react = framing_plan[i]['pip_reaction']
        cur_sbox = _stage_box_for_mode(cur_mode, cur_split_side)
        finley_cx_target = 307
        inward_side = 0 if pilot else 1
        if i == 0 and not s.get('chart') and not s.get('chart_type'):
            s['chart_type'] = 'versus_dossier'

        n_kfs = max(2, min(10, math.ceil(scene_dur / 5.0) + 1))
        rel_times = [round(scene_dur * (k + 0.35) / n_kfs, 3) for k in range(n_kfs)]
        pose_cycle = ('explaining', 'pointing_b', 'thinking', 'confident', 'stressed_pointing')
        kf_paths: list[Path] = []
        for k_idx, t in enumerate(rel_times):
            global_t = clock_sec + t
            sub_idx = next((si for si, (s0, s1) in enumerate(slices) if t < s1 or si == len(slices) - 1), 0)
            sub_elapsed = max(0.4, t - slices[sub_idx][0])
            row_target = {'card_cx': 1240, 'active_row_cy': 525}
            frame_text_boxes: list[tuple[int, int, int, int]] = []
            active_chunk = next((c for c in chunks if c['start'] <= t < c['end']), chunks[min(k_idx, len(chunks) - 1)] if chunks else None)
            if active_chunk is None and str(s.get('spoken_text') or '').strip():
                words_fb = str(s['spoken_text']).split()[:3]
                active_chunk = {'text': ' '.join(words_fb), 'start': 0.0, 'end': scene_dur, 'words': []}

            if pilot:
                loc_frame = (revealed if k_idx > 0 else cur_backdrop_rgb).copy()
                loc_draw = ImageDraw.Draw(loc_frame)
                if i in (4, 5, 8, 10):
                    comparison_receipts(loc_draw, cfg, i, 99.0 if k_idx > 0 else 0.0, {'total': 0.5, 'left_result': 0.5, 'right_result': 0.5, 'together': 1.0})
                else:
                    _draw_dynamic_stage(
                        loc_draw, cfg, i, len(shots), sub_idx, len(slices), sub_elapsed, s,
                        scene_t=t, marks=marks, canvas_img=loc_frame, row_target_out=row_target,
                    )
                loc_rig_sz = 790
                loc_aim = None
                loc_gaze = 0.0
                target_pose = 'explaining'
            else:
                loc_frame = cur_backdrop_rgb.copy()
                loc_draw = ImageDraw.Draw(loc_frame)
                if cur_sbox is not None:
                    _composite_rgba_onto(loc_frame, steady_header_layer)
                    _draw_dynamic_stage(
                        loc_draw, cfg, i, len(shots), sub_idx, len(slices), sub_elapsed, s,
                        scene_t=max(0.25, t), marks=marks, canvas_img=loc_frame, row_target_out=row_target, stage_box=cur_sbox,
                    )
                else:
                    render_center_stage_kinetic_backdrop(
                        loc_frame, cfg, heading,
                        subtitle=str(s.get('evidence') or ''),
                        progress=min(1.0, (k_idx + 1) / max(1, len(rel_times))), return_boxes=frame_text_boxes,
                    )
                loc_rig_sz = 640 if cur_mode == 'center_stage' else 760
                scale_est = loc_rig_sz / RIG_HEIGHT
                feet_target_y = 886
                finley_y_est = feet_target_y - round(loc_rig_sz * FEET_BOT_NORM)
                loc_aim = None if cur_mode in ('center_stage', 'fullscreen_data', 'pip_reaction') else (
                    RIG_CENTER + (row_target['card_cx'] - finley_cx_target) / scale_est,
                    (row_target['active_row_cy'] - finley_y_est) / scale_est,
                )
                if cur_mode == 'pip_reaction':
                    target_pose = PIP_REACTION_TO_POSE.get(cur_pip_react, 'surprised')
                elif cur_mode == 'center_stage':
                    target_pose = ('confident' if k_idx == len(rel_times) - 1 else ('thinking' if k_idx % 2 == 1 else 'explaining'))
                else:
                    raw_pose = ('confident' if k_idx == len(rel_times) - 1 else pose_cycle[(i + k_idx) % len(pose_cycle)])
                    target_pose = raw_pose if inward_side == 0 else resolve_inward_pose_name(raw_pose, inward_side)
                loc_gaze = 0.0 if inward_side == 0 else (3.5 * inward_side)

            rig_key = (
                target_pose,
                inward_side,
                round(loc_gaze, 1),
                (round(loc_aim[0], 1), round(loc_aim[1], 1)) if loc_aim else None,
                loc_rig_sz,
                k_idx % 2,
            )
            rig = rig_cache.get(rig_key)
            if rig is None:
                rig_raw = render_finley_rig(
                    target_pose, target_pose, 1.0, True, round(global_t * eff_fps),
                    fps=eff_fps, pose_elapsed=0.6, speech_energy=0.6, tie_hex=tie_hex,
                    inward_side=inward_side, prev_inward_side=inward_side,
                    aim_rig_target=loc_aim, gaze_px=loc_gaze,
                )
                rig_raw.thumbnail((500 if not pilot else 540, loc_rig_sz), Image.Resampling.LANCZOS)
                rig = rig_raw
                rig_cache[rig_key] = rig
            if pilot:
                loc_frame.paste(rig, (60, 1010 - rig.height), rig)
                finley_cx_actual, finley_y_paste = 310, 220
            elif cur_mode == 'fullscreen_data':
                finley_cx_actual, finley_y_paste = -200, 925 - round(loc_rig_sz * FEET_BOT_NORM)
            elif cur_mode == 'pip_reaction':
                render_pip_reaction_badge(loc_frame, rig, cx=1720, cy=880, radius=125, border_hex='#1B6B63', border_px=3)
                finley_cx_actual, finley_y_paste = 1720, 755
            else:
                feet_target_y = 886
                finley_y_paste = feet_target_y - round(rig.height * FEET_BOT_NORM)
                sh_w, sh_h = round(rig.height * 0.30), round(rig.height * 0.045)
                sh_img = Image.new('RGBA', (max(20, sh_w), max(6, sh_h)), (0, 0, 0, 0))
                ImageDraw.Draw(sh_img, 'RGBA').ellipse((0, 0, sh_img.width - 1, sh_img.height - 1), fill=GROUND_SHADOW_RGBA)
                _composite_rgba_onto(loc_frame, sh_img, (finley_cx_target - sh_img.width // 2, feet_target_y - sh_img.height // 2))
                loc_frame.paste(rig, (finley_cx_target - rig.width // 2, finley_y_paste), rig)
                finley_cx_actual = finley_cx_target

            if not pilot:
                render_top_act_progress_bar(
                    loc_frame, cfg, stage_key=stage_key,
                    episode_progress=global_t / total_episode_dur,
                    act_elapsed=max(0.0, global_t - cur_act_start_t),
                )
                if 0.65 <= (global_t / total_episode_dur) <= 0.80:
                    ic_draw = ImageDraw.Draw(loc_frame, 'RGBA')
                    # Top-left badge above Finley's stage so it never collides with right-stage serif headlines
                    ic_box = (40, 32, 460, 78)
                    ic_draw.rounded_rectangle(ic_box, radius=14, fill=(22, 32, 42, 232), outline=pal['gold'], width=2)
                    ic_draw.text((250, 55), 'NEXT IN THE MARGIN AUDIT ↗', font=load_sans_font(cfg, 18), fill='#FAF9F5', anchor='mm')
                loc_draw = ImageDraw.Draw(loc_frame)
            _draw_landscape_caption(loc_draw, cfg, active_chunk, t)

            kf_path = kf_dir / f'scene_{i:02d}_kf_{k_idx}.png'
            loc_frame.save(kf_path, format='PNG', compress_level=1)
            kf_paths.append(kf_path)

            telemetry_frames.append(
                extract_frame_kinematics_telemetry(
                    frame_idx=round(global_t * eff_fps),
                    t=global_t,
                    finley_cx=finley_cx_actual,
                    finley_y=finley_y_paste,
                    size=loc_rig_sz,
                    pose_name=target_pose,
                    inward_side=inward_side,
                    aim_rig_target=loc_aim,
                    gaze_px=loc_gaze,
                    pose_elapsed=0.6,
                    has_chart=(not pilot and cur_mode != 'center_stage'),
                    story_role=stage_key,
                    card_side=('left' if (cur_mode == 'split_stage' and cur_split_side == 'right') else 'right'),
                    prev_pose=target_pose,
                    pose_blend=1.0,
                    is_speaking=True,
                    fps=eff_fps,
                    speech_energy=0.6,
                    framing_mode=cur_mode,
                    text_boxes=frame_text_boxes,
                    caption_cx=(960.0 if active_chunk else None),
                    caption_y=(970.0 if active_chunk else None),
                )
            )

        compile_jobs.append((i, kf_paths, scene_dur, kf_dir / f'scene_{i:02d}.mp4'))
        clock_sec += scene_dur

    print(f'[Render] Compiling {len(compile_jobs)} Long-Form keyframe clips at 1920x1080@{eff_fps}fps...', flush=True)
    compiled_clips: list[Path] = [Path()] * len(compile_jobs)

    def _compile_lf_one(job: tuple[int, list[Path], float, Path]) -> tuple[int, Path]:
        j_idx, kfs, j_dur, j_out = job
        compile_keyframe_scene_clip(kfs, j_dur, j_out, fps=eff_fps, transition_sec=0.35)
        print(f'[Render] Scene {j_idx + 1}/{len(compile_jobs)} compiled ({j_dur:.1f}s)', flush=True)
        return j_idx, j_out

    max_compile_workers = min(8, os.cpu_count() or 4, max(1, len(compile_jobs)))
    with ThreadPoolExecutor(max_workers=max_compile_workers) as pool:
        for j_idx, j_out in pool.map(_compile_lf_one, compile_jobs):
            compiled_clips[j_idx] = j_out

    if not pilot and cursor >= 60.0:
        # Append 12-second End-Screen Outro Slate (NEXT EPISODE + FULL PLAYLIST boxes)
        slate_img = _draw_landscape_story_backdrop(cfg, 'edge_cases_and_rule')
        s_draw = ImageDraw.Draw(slate_img, 'RGBA')
        draw_tracked_text(s_draw, (960, 110), 'THE MARGIN AUDIT — CONTINUE WATCHING', load_sans_font(cfg, 24), pal['muted'], tracking=0.08, anchor='mm', uppercase=True)
        s_draw.text((960, 175), 'Keep Auditing the Numbers', font=load_serif_font(cfg, 54), fill=pal['ink'], anchor='mm')
        draw_editorial_plate(s_draw, (220, 340, 860, 720), surface='dark', radius=22, accent_bar=pal['teal'], theme_cfg=cfg)
        s_draw.text((540, 415), 'NEXT EPISODE', font=load_sans_font(cfg, 26), fill=pal['gold'], anchor='mm')
        s_draw.text((540, 520), 'Next Behavioral Money Audit', font=load_sans_font(cfg, 32), fill='#FAF9F5', anchor='mm')
        draw_editorial_plate(s_draw, (1060, 340, 1700, 720), surface='dark', radius=22, accent_bar=pal['gold'], theme_cfg=cfg)
        s_draw.text((1380, 415), 'FULL PLAYLIST', font=load_sans_font(cfg, 26), fill=pal['gold'], anchor='mm')
        s_draw.text((1380, 505), 'The Margin Audit —', font=load_sans_font(cfg, 28), fill='#FAF9F5', anchor='mm')
        s_draw.text((1380, 548), 'Complete Money Math Library', font=load_sans_font(cfg, 28), fill='#FAF9F5', anchor='mm')
        slate_kf = kf_dir / 'outro_slate.png'
        slate_img.save(slate_kf, format='PNG', compress_level=1)
        outro_mp4 = kf_dir / 'outro_slate.mp4'
        compile_keyframe_scene_clip([slate_kf], 12.0, outro_mp4, fps=eff_fps)
        compiled_clips.append(outro_mp4)
        # Add gentle -24 dBFS warm ambient chord ONLY under the 12s outro slate.
        from engine.renderer.audio_mixer import generate_procedural_ambient_bed
        outro_bed_wav = work / 'outro_bed.wav'
        generate_procedural_ambient_bed(outro_bed_wav, 12.0, sample_rate=44100, rms_db=-24.0, fade_sec=0.8)
        padded_mixed = work / 'weekly_with_outro.m4a'
        subprocess.run(
            [
                ff, '-y', '-v', 'error', '-i', str(mixed), '-i', str(outro_bed_wav),
                '-filter_complex',
                f'[0:a]apad=pad_dur=12[v];[1:a]lowpass=f=420,adelay={round(cursor * 1000)}|{round(cursor * 1000)},afade=t=in:st={cursor:.3f}:d=0.6,afade=t=out:st={cursor + 10.5:.3f}:d=1.5[b];[v][b]amix=inputs=2:duration=first:normalize=0[out]',
                '-map', '[out]', '-c:a', 'aac', '-b:a', '192k', '-ar', '44100', '-ac', '2',
                str(padded_mixed),
            ],
            check=True,
        )
        mixed = padded_mixed
        cursor += 12.0

    concat_scene_clips_with_audio(compiled_clips, mixed, output, work_dir=work)
    print(f'[Render] Long-form episode compiled to {output} ({cursor:.2f}s)', flush=True)
    chapters = build_chapters(episode.get('scenes') or [], [len(pcm) / 24000 for pcm in clips])
    episode['chapters'] = chapters
    sub_beat_events_all: list[dict] = []
    ev_cursor = 0.0
    for idx_c, pcm_c in enumerate(clips):
        c_dur = len(pcm_c) / 24000
        sh_i = shots[idx_c] if idx_c < len(shots) else {}
        sub_beat_events_all.extend(generate_sub_beat_events(
            c_dur, start_sec=ev_cursor, fps=eff_fps,
            shot_role=sh_i.get('stage'), chart=sh_i.get('chart'), base_pose=str(sh_i.get('pose') or 'explaining'),
        ))
        ev_cursor += c_dur
    narration_text = ' '.join(
        str(sc.get('spoken_text') or '').strip()
        for sc in (episode.get('scenes') or [])
        if isinstance(sc, dict) and str(sc.get('spoken_text') or '').strip()
    )
    tele_target = Path(telemetry_path) if telemetry_path is not None else (work / 'telemetry.json')
    tele_target.parent.mkdir(parents=True, exist_ok=True)
    tele_payload = {
        'content_mode': 'longform',
        'width': 1920,
        'height': 1080,
        'fps': eff_fps,
        'duration_sec': round(cursor, 4),
        'title': str(episode.get('title') or ''),
        'thumbnail_text': str(episode.get('thumbnail_text') or ''),
        'narration_text': narration_text,
        'sub_beat_events': sub_beat_events_all,
        'scene_transition_times': scene_transition_times,
        'endscreen_safe_zones': [[220, 340, 860, 720], [1060, 340, 1700, 720]],
        'chart_sync_checks': chart_sync_checks,
        'frames': telemetry_frames,
    }
    if cursor >= 30.0:
        tele_payload['chapters'] = chapters
    tele_target.write_text(json.dumps(tele_payload), encoding='utf-8')
    episode['_telemetry_path'] = str(tele_target)


def build_sample_longform_episode(plan: dict, cfg: dict | None = None) -> dict:
    """Build a zero-API-cost 3-act everyday case study matching the resolved conditional tier."""
    del cfg
    tier = str(plan.get('duration_tier') or 'standard_4_5m')
    if tier in ('pilot_8_9m', 'extended_7_9m'):
        scenes = [
            {
                'stage': 'setup_and_trap',
                'heading': 'Four Thousand Cash Dilemma',
                'evidence': '$4,000 at 4% vs Cash',
                'chart_type': 'versus_dossier',
                'spoken_text': (
                    "Household Alpha pays off a four-thousand-dollar car loan at four percent, while Household Bravo keeps "
                    "every dollar in cash—and twelve months later Bravo finishes three hundred twenty dollars ahead. "
                    "After months of skipping takeout and stretching paychecks, wiping out that debt feels grown-up on payday. "
                    "Yet the real culprit isn't the four percent headline rate—it's a four-word liquidity trap we'll expose in Act 2."
                ),
            },
            {
                'stage': 'setup_and_trap',
                'heading': 'Why Debt Payoff Tempts Us',
                'evidence': 'Zero monthly bill feels safe',
                'spoken_text': (
                    "Every money slogan tells you to hate debt and zero out every balance the second spare cash lands in "
                    "checking. Watching a three-hundred-fifty-dollar car payment vanish feels like instant oxygen before "
                    "rent and groceries hit next month. That visible monthly relief is sneaky. It nudges sharp savers into "
                    "ignoring what happens the morning checking hits zero and three autopays draft at once."
                ),
            },
            {
                'stage': 'setup_and_trap',
                'heading': 'The Overlooked Liquidity Gap',
                'evidence': 'Buffer drops from $4,000 to $0',
                'spoken_text': (
                    "Debt payoff in a tight month is a strict one-way door. Once four thousand dollars "
                    "leaves your account to clear a four percent car note, you can't ring the lender and ask for two "
                    "grand back when a dental crown, boiler valve, or clutch gives up. You've traded cheap four percent "
                    "interest for zero breathing room. Refilling that cushion takes months."
                ),
            },
            {
                'stage': 'setup_and_trap',
                'heading': 'Two Household Paths Diverge',
                'evidence': 'Path A: $0 cash vs Path B: $4,000',
                'spoken_text': (
                    "So let's put two identical commuters side by side for twelve months with clean numbers on a napkin. "
                    "Household Alpha drains every dollar of its four-thousand-dollar cushion on day one just to own the "
                    "hatchback outright before Friday. Household Bravo keeps all four thousand dollars in an easy-access "
                    "four percent savings account and just pays the regular monthly car bill."
                ),
            },
            {
                'stage': 'setup_and_trap',
                'heading': 'Sticker Rate vs Real Cost',
                'evidence': '4% APR = $160 per year',
                'spoken_text': (
                    "Before anything breaks, check what that four percent rate actually costs instead of guessing with "
                    "your gut. Four percent on four thousand dollars is roughly one hundred sixty dollars over a full "
                    "twelve months—just over thirteen bucks a month on a shrinking balance. Most folks picture thousands "
                    "bleeding out in interest when the real annual bill is one lukewarm cafe lunch a week. Seeing the "
                    "actual number takes the panic down."
                ),
            },
            {
                'stage': 'setup_and_trap',
                'heading': 'Car Equity Cannot Pay Bills',
                'evidence': 'Paid-off car != cash',
                'spoken_text': (
                    "Think about how real emergencies behave when checking sits at zero during a wet November week. You "
                    "can't unbolt a car fender or hand the pharmacist a paid-off vehicle title when an urgent prescription "
                    "or forty-five-minute train replacement pops up on Thursday afternoon. Equity trapped in a parked "
                    "hatchback won't cover rent or power tonight. Cash in checking settles the bill before dinner and "
                    "keeps your credit clean."
                ),
            },
            {
                'stage': 'setup_and_trap',
                'heading': 'When Surprise Bills Strike',
                'evidence': '$2,000 repair on 24% card',
                'pause_after_sec': 0.6,
                'spoken_text': (
                    'Real households rarely cruise through twelve consecutive months without a single unexpected cash shock. '
                    'Suppose in month four a dead alternator, timing sensor, or urgent home plumbing leak demands two '
                    'thousand dollars up front before Monday morning commuting begins. '
                    'Before Column B unlocks—guess what that twenty-four percent fallback card steals over twelve months compared to a four percent car note?'
                ),
            },
            {
                'stage': 'math_simulation',
                'heading': 'Step One: Alpha Savings',
                'evidence': '4% avoided = +$160/yr',
                'spoken_text': (
                    "Let's settle that three-hundred-twenty-dollar swing right away by walking through Household Alpha's "
                    "twelve-month receipt line by line. By clearing four thousand dollars on day one, Alpha dodges roughly "
                    "one hundred sixty dollars of scheduled car interest for the year. On paper, before any mechanic enters "
                    "the story, Alpha sits one hundred sixty dollars ahead of checking. Everything looks spotless until repair month hits."
                ),
            },
            {
                'stage': 'math_simulation',
                'heading': 'Step Two: 24% Card Spike',
                'evidence': '24% on $2,000 = $480/yr',
                'spoken_text': (
                    'Now plug the two thousand dollar surprise repair directly into Household Alpha’s receipt at twenty-four '
                    'percent revolving credit card interest. Twenty-four percent on two thousand dollars generates four '
                    'hundred eighty dollars in annualized interest charges across twelve months, or forty dollars every single '
                    'month until cleared. Even paying that balance down aggressively over six months still adds costly '
                    'high-interest financing charges on top.'
                ),
            },
            {
                'stage': 'math_simulation',
                'heading': 'Step Three: Bravo Cash Yield',
                'evidence': '4% savings offsets $160',
                'spoken_text': (
                    'Next examine Household Bravo across the exact same twelve-month calendar and two thousand dollar breakdown. '
                    'Bravo kept four thousand dollars parked inside a four percent liquid high-yield savings account while '
                    'paying four percent on the auto loan, earning roughly one hundred sixty dollars in bank interest that '
                    'offsets the auto interest nearly dollar for dollar before ordinary income taxes arrive next spring. Both sides effectively net out before taxes while cash stays completely liquid.'
                ),
            },
            {
                'stage': 'math_simulation',
                'heading': 'Step Four: Paying With Cash',
                'evidence': '$4,000 - $2,000 = $2,000 left',
                'spoken_text': (
                    'When the two thousand dollar repair invoice arrives in month four, Bravo transfers cash straight out of '
                    'savings the exact same afternoon without touching a credit card or paying a single dollar of '
                    'twenty-four percent interest. Two thousand dollars still remains inside checking as a working safety '
                    'buffer for rent, groceries, and electric bills while the regular car loan keeps shrinking steadily. Zero high-interest credit card debt enters Bravo’s budget at all.'
                ),
            },
            {
                'stage': 'math_simulation',
                'heading': 'The Turning Point Receipt',
                'evidence': '$320 net swing in Year 1',
                'spoken_text': (
                    'Put both year-end household receipts side by side and the exact mathematical turning point jumps off '
                    'the page right away. Alpha avoided one hundred sixty dollars on the car loan, then surrendered up to '
                    'four hundred eighty dollars to emergency credit card interest, finishing three hundred twenty dollars '
                    'behind. Bravo paid zero card interest and preserved a working two-thousand-dollar emergency reserve balance. Maintaining access to liquid cash flips the entire twelve-month household outcome cleanly.'
                ),
            },
            {
                'stage': 'math_simulation',
                'heading': 'Hidden Overdraft Multiplier',
                'evidence': '3 x $35 overdraft = $105',
                'spoken_text': (
                    'Even if Household Alpha dodges a credit card completely and stretches checking down to the wire around '
                    'rent week, operating at a zero cash floor triggers silent bank penalty fees. Just three thirty-five '
                    'dollar overdrafts or one returned utility draft during a tight paycheck cycle instantly erase one '
                    'hundred five dollars of that car-loan interest win because thin margins magnify every small timing miss. Protecting a buffer stops small calendar mismatches from compounding into fees.'
                ),
            },
            {
                'stage': 'math_simulation',
                'heading': 'Paycheck Timing Squeeze',
                'evidence': '14-day bill gap = $75 cost',
                'spoken_text': (
                    'Consider a completely routine fourteen-day paycheck timing gap when auto insurance drafts on the first '
                    'of the month while apartment rent clears on the second and Friday wages land on the fifth. Without a '
                    'working reserve cushion, tight households either trigger bounced-payment fees or float groceries on '
                    'revolving credit at twenty-four percent APR, adding seventy-five dollars in friction every quiet winter quarter. Even calm payweeks demand breathing room inside everyday checking accounts.'
                ),
            },
            {
                'stage': 'math_simulation',
                'heading': 'Rebuilding Buffer Slowness',
                'evidence': '$250/mo = 16 months to refill',
                'spoken_text': (
                    'Look closely at the quiet recovery timeline after emptying your savings account all at once to clear '
                    'that four percent car loan balance. If a working household saves two hundred fifty dollars each month '
                    'after paying rent, commuting passes, and groceries, rebuilding a four thousand dollar reserve takes '
                    'sixteen uninterrupted months. Yet what happens when that exact four thousand dollar balance sits on a '
                    'twenty-two percent credit card costing eight hundred eighty dollars a year—does keeping cash still win next?'
                ),
            },
            {
                'stage': 'edge_cases_and_rule',
                'heading': 'Edge Case: High APR Debt',
                'evidence': '22% card > 4% savings',
                'spoken_text': (
                    'Here is the exact flip on that eight-hundred-eighty-dollar twenty-two percent balance so our household '
                    'decision rule works under real pressure. Unlike a four percent car note, four thousand dollars at '
                    'twenty-two percent burns eight hundred eighty dollars every year, crushing any savings yield. Holding '
                    'a starter one-thousand-dollar floor and attacking high APR wins fast once core bills stay covered.'
                ),
            },
            {
                'stage': 'edge_cases_and_rule',
                'heading': 'Edge Case: Six-Month Fund',
                'evidence': '$12,000 buffer changes math',
                'spoken_text': (
                    'Here is the second clean reversal point where prepaying a four percent auto loan becomes smart household '
                    'math. Suppose a salaried saver already holds twelve thousand dollars covering six full months of '
                    'essential rent, heat, utilities, and groceries, plus four thousand spare dollars sitting idle in a '
                    'zero-yield checking account. Retiring the four percent note with surplus never compromises family liquidity.'
                ),
            },
            {
                'stage': 'edge_cases_and_rule',
                'heading': 'High-Fee Overdraft Trap',
                'evidence': '$2,000 repair at 36% APR',
                'spoken_text': (
                    'The exact same ratio holds true anywhere when comparing a low four percent personal car loan '
                    'against an emergency overdraft or high-fee credit line. Many overdraft lines charge roughly '
                    'thirty-six percent annualized interest, whereas keeping a four-thousand-dollar liquid reserve '
                    'prevents that spiral. Giving up cash pushes tight budgets into borrowing nearly nine times costlier.'
                ),
            },
            {
                'stage': 'edge_cases_and_rule',
                'heading': 'Break-Even Buffer Threshold',
                'evidence': '1-month essentials floor',
                'spoken_text': (
                    'Measure the exact mathematical break-even point between faster debt payoff and liquid safety before '
                    'signing any lump-sum check. Whenever prepaying low-rate debt drags liquid checking below one full '
                    'month of essential rent and grocery bills, a single repair forces borrowing five times costlier. Above '
                    'three months of core household expenses, extra principal payments carry almost zero emergency borrowing risk. Match every lump-sum prepayment strictly to real liquid emergency reserve strength.'
                ),
            },
            {
                'stage': 'edge_cases_and_rule',
                'heading': 'Tax Drag on Savings Yield',
                'evidence': '4% gross vs ~3% after tax',
                'spoken_text': (
                    "Let's also price in tax drag on bank interest so the numbers hold up across both US and UK brackets. If "
                    "taxes shave twenty-five percent off your savings interest, a four percent account nets three percent "
                    "after tax. That leaves just a one percent spread—forty dollars a year on four grand—for round-the-clock "
                    "emergency cash flexibility. Price the real after-tax spread, never the shiny headline rate."
                ),
            },
            {
                'stage': 'edge_cases_and_rule',
                'heading': 'Three-Question Stress Test',
                'evidence': 'Rate gap vs Buffer months',
                'spoken_text': (
                    'Before sending spare savings toward any low-rate loan principal, run this quick three-question stress '
                    'test on a blank scrap of paper at home. First, compare your after-tax loan interest rate directly '
                    'against your safest liquid bank yield. Second, count full months of housing and groceries left after '
                    'paying. Third, price your emergency borrowing rate if unexpected trouble strikes next morning.'
                ),
            },
            {
                'stage': 'edge_cases_and_rule',
                'heading': 'Buffer-First Decision Rule',
                'evidence': 'Protect buffer below 6% APR',
                'spoken_text': (
                    'Low-rate debt often feels heavy psychologically at the kitchen table, yet illiquidity is what actually '
                    'breaks a household budget during an unexpected repair month. Protect one to three months of core '
                    'liquid expenses first whenever loan rates sit below six percent, and accelerate extra principal payments '
                    'only with genuine surplus dollars resting safely above that working household emergency cash floor.'
                ),
            },
        ]
        return {
            'title': 'Why Clearing a $4,000 4% Car Loan Costs $320',
            'thumbnail_text': '$4K vs BUFFER',
            'thumbnail_archetype': str(plan.get('thumbnail_archetype') or 'split_contrast'),
            'thumbnail_variant': str(plan.get('thumbnail_variant') or 'split_contrast_v1'),
            'description': (
                "Paying off a $4,000 car loan at 4% feels smart until one Tuesday repair hits with zero cash left. "
                "This three-act breakdown compares annual interest saved against emergency borrowing costs for US and UK households."
            ),
            'tags': ['debt vs savings', 'emergency fund', 'personal finance math', '4% loan vs cash'],
            'duration_tier': tier,
            'pilot_id': str(plan.get('pilot_id') or ''),
            'is_pilot': bool(plan.get('is_pilot')),
            'topic_id': 'money-01',
            'topic_pillar': 'savings_vs_investing',
            'stages': list(plan.get('acts') or _THREE_ACT_OUTLINE),
            'scenes': scenes,
        }

    scenes = [
        {
            'stage': 'setup_and_trap',
            'heading': 'The Free Shipping Trap',
            'evidence': '$6 fee vs $14 add-on',
            'spoken_text': (
                'Adding a fourteen dollar bottle of soap to avoid a six dollar delivery fee raises your checkout '
                'total by eight dollars, yet shoppers do it every evening. On screen, thirty dollars sits in your '
                'basket right next to a bold banner promising free shipping at forty dollars. Paying six dollars for '
                'nothing feels painful, while tossing one extra item in feels smart.'
            ),
        },
        {
            'stage': 'setup_and_trap',
            'heading': 'Why Zero Feels Like Free',
            'evidence': '$30 basket + $6 shipping',
            'spoken_text': (
                'Behavioral math calls this the zero-price illusion because a zero next to shipping hides the real '
                'item added to the bill. Instead of evaluating whether you actually need fourteen dollar soap this '
                'week, your brain celebrates deleting a six dollar fee. Checkout pages highlight the waived delivery '
                'charge in bright green while keeping the higher total quietly below.'
            ),
        },
        {
            'stage': 'setup_and_trap',
            'heading': 'Two Receipts Side by Side',
            'evidence': '$36 vs $44 checkout',
            'spoken_text': (
                'Compare the exact two receipts at the moment you click buy. Receipt Alpha keeps the thirty dollar '
                'basket, pays six dollars for shipping, and stops at thirty-six dollars leaving your bank account. '
                'Receipt Bravo adds a fourteen dollar soap bottle to hit forty-four dollars, gets zero shipping, and '
                'leaves you eight dollars poorer tonight.'
            ),
        },
        {
            'stage': 'setup_and_trap',
            'heading': 'The Impulse Upgrade Cost',
            'evidence': '$8 extra cash gone today',
            'spoken_text': (
                'Notice that nobody forced that fourteen dollar extra bottle into your Tuesday budget. If you walked '
                'into a neighborhood shop and saw a six dollar delivery coupon that required spending fourteen dollars '
                'on random clutter, you would walk straight past it. Online thresholds disguise that exact eight dollar '
                'overpayment inside a convenience badge.'
            ),
        },
        {
            'stage': 'math_simulation',
            'heading': 'When You Already Needed It',
            'evidence': 'Planned $14 soap flips it',
            'spoken_text': (
                'Now let us test the realistic consumer counter-case across two weeks instead of one evening. Suppose '
                'you truly run out of that exact fourteen dollar soap every month and were going to order it in five '
                'days anyway. Under those strict conditions, Receipt Alpha later pays another delivery fee or makes an '
                'extra trip across town.'
            ),
        },
        {
            'stage': 'math_simulation',
            'heading': 'Two-Trip Receipt Comparison',
            'evidence': '$50 two trips vs $44 once',
            'spoken_text': (
                'Add the second planned order onto Receipt Alpha to make the two timelines genuinely comparable. Thirty '
                'dollars plus six dollars tonight is thirty-six dollars, and ordering fourteen dollar soap next week '
                'with zero fee still reaches fifty dollars if shipping repeats, or forty-four dollars if shipped free. '
                'Combining planned staples genuinely saves six dollars.'
            ),
        },
        {
            'stage': 'math_simulation',
            'heading': 'Unplanned Clutter Math',
            'evidence': '52 weeks x $8 = $416/yr',
            'spoken_text': (
                'Look at what happens when the extra fourteen dollar item is an impulse filler you never planned to '
                'replace. Across twenty-six biweekly online orders in a year, adding an eight dollar net margin leak '
                'every checkout quietly drains two hundred eight dollars. If a household falls for that lure weekly, '
                'the leak climbs to four hundred sixteen dollars.'
            ),
        },
        {
            'stage': 'math_simulation',
            'heading': 'Hidden Return Friction',
            'evidence': 'Unused item = 100% loss',
            'spoken_text': (
                'Cart-padding carries a second hidden cost that never appears on the checkout confirmation screen: '
                'storage clutter and expiry waste. Half-used sauces, backup cables, or impulse snacks bought purely to '
                'clear a forty dollar threshold lose one hundred percent of their fourteen dollar price tag whenever '
                'they sit untouched in a cupboard.'
            ),
        },
        {
            'stage': 'edge_cases_and_rule',
            'heading': 'The True Break-Even Rule',
            'evidence': 'Staple cost > fee + storage',
            'spoken_text': (
                "So when do the numbers actually flip in your favor? Adding an item to get free shipping wins only "
                "when three tests pass together: you'll genuinely use it soon, you're paying its normal unit price "
                "with zero markup, and bundling it now saves a second paid delivery or cross-town trip later."
            ),
        },
        {
            'stage': 'edge_cases_and_rule',
            'heading': 'Edge Case: Wait Until Friday',
            'evidence': 'Wait 4 days = $0 fee',
            'spoken_text': (
                'Notice the simplest third option that checkout timers want you to forget: waiting four days. Keeping '
                'your thirty dollar item in a saved list until normal household staples bring the cart naturally above '
                'forty dollars eliminates both the six dollar shipping fee and the fourteen dollar filler spend at the '
                'same time.'
            ),
        },
        {
            'stage': 'edge_cases_and_rule',
            'heading': 'Three-Second Cart Audit',
            'evidence': 'Ask: Needed this before?',
            'spoken_text': (
                'Before tapping checkout on any cart below a free-shipping threshold, pause for three seconds and run '
                'one honest question. Would I pay full cash for this extra item on a separate zero-promotion Tuesday? '
                'If the answer is no, paying the smaller six dollar delivery fee actually leaves more cash in your pocket.'
            ),
        },
        {
            'stage': 'edge_cases_and_rule',
            'heading': 'Final Checkout Takeaway',
            'evidence': 'Compare total out-of-pocket',
            'spoken_text': (
                'Never let a six dollar shipping badge bully you into spending fourteen unplanned dollars just to feel '
                'clever at checkout. Always judge the entire final receipt leaving your checking account rather than '
                'chasing a zero on one line item. Compare the full total before adding items just to waive a fee.'
            ),
        },
    ]
    return {
        'title': 'Why Paying $14 to Dodge a $6 Fee Costs You $8',
        'thumbnail_text': '$6 vs $14',
        'thumbnail_archetype': str(plan.get('thumbnail_archetype') or 'split_contrast'),
        'thumbnail_variant': str(plan.get('thumbnail_variant') or 'split_contrast_v1'),
        'description': (
            "Tossing a $14 bottle of soap into your cart to dodge a $6 delivery fee quietly raises your bill by $8. "
            "Here's a quick three-second test showing when free shipping saves money and when it doesn't."
        ),
        'tags': ['free shipping trap', 'checkout math', 'personal finance', 'smart spending'],
        'duration_tier': 'standard_4_5m',
        'pilot_id': '',
        'is_pilot': False,
        'topic_id': 'shipping-threshold',
        'topic_pillar': 'hidden_fees',
        'stages': list(plan.get('acts') or _THREE_ACT_OUTLINE),
        'scenes': scenes,
    }


def render_sample_longform_preview(
    cfg: dict,
    preview_path: Path,
    *,
    tier: str = 'auto',
    thumbnail_path: Path | None = None,
    thumb_archetype: str | None = None,
) -> dict:
    """Render a zero-API-cost local long-form preview (honoring 4-5m vs 7-9m rules) without uploading."""
    history = json.loads(HISTORY.read_text(encoding='utf8')) if HISTORY.exists() else [{'video_id': 'seed', 'title': 'Seed'}]
    analytics_state = load_analytics_state(DEFAULT_ANALYTICS_STATE_PATH)
    if tier == 'standard_4_5m':
        sample_topic = {'id': 'shipping-threshold', 'idea': 'Spend $14 to Save $6 on Shipping', 'depth_stages': 2, 'topic_pillar': 'hidden_fees'}
        plan = plan_longform_episode(history, cfg, analytics_state=analytics_state, topic_candidate=sample_topic, tier='standard_4_5m')
    elif tier in ('extended_7_9m', 'pilot_8_9m'):
        sample_topic = {'id': 'money-01', 'idea': 'When paying off low-rate debt reduces the cash buffer', 'topic_pillar': 'savings_vs_investing'}
        plan = plan_longform_episode(history, cfg, analytics_state=analytics_state, topic_candidate=sample_topic, tier=tier)
    else:
        plan = plan_longform_episode(history, cfg, analytics_state=analytics_state, tier='auto')

    episode = build_sample_longform_episode(plan, cfg)
    validation_err = validate_longform_episode(episode, plan, [])
    if validation_err:
        raise RuntimeError(f'Sample long-form failed validation: {validation_err}')

    closing = closing_line(cfg['outro'], ' '.join(s['spoken_text'] for s in episode['scenes']), script_data=episode)
    episode['scenes'][-1]['spoken_text'] += ' ' + closing

    models = yaml.safe_load(Path('config/models.yaml').read_text(encoding='utf-8'))
    preview_path.parent.mkdir(parents=True, exist_ok=True)
    thumb_out = thumbnail_path or preview_path.with_name(f'{preview_path.stem}-thumb.png')
    tele_out = preview_path.with_name(f'{preview_path.stem}-telemetry.json')
    with TemporaryDirectory(prefix='marginofmath-longform-sample-') as td:
        tmp_mp4 = Path(td) / 'sample_longform.mp4'
        render(
            episode, cfg, models, Path(td), tmp_mp4, False,
            duration_range=tuple(plan['duration_sec']),
            target_mid_sec=plan['target_mid_sec'],
            offline_director=True,
            telemetry_path=tele_out,
        )
        copyfile(tmp_mp4, preview_path)
    chosen_arch = thumb_archetype if thumb_archetype in THUMBNAIL_ARCHETYPES else None
    render_longform_thumbnail(episode, cfg, thumb_out, archetype=chosen_arch, sample=True)
    chapters = episode.get('chapters') or []
    print(
        f"Sample long-form preview rendered: {preview_path} ({plan['duration_tier']}, "
        f"{len(chapters)} chapters, thumb={thumb_out}, archetype={episode.get('thumbnail_archetype')})",
        flush=True,
    )
    return {
        'video_path': str(preview_path),
        'thumbnail_path': str(thumb_out),
        'telemetry_path': str(tele_out),
        'thumbnail_archetype': episode.get('thumbnail_archetype', ''),
        'thumbnail_variant': episode.get('thumbnail_variant', ''),
        'duration_tier': plan['duration_tier'],
        'chapters': chapters,
        'title': episode['title'],
    }


def _replace_obvious_episode(episode, plan, history, cfg, models, analytics_state, feedback, *, max_replans: int = 2):
    """Obviousness gate for long-form: re-plan on another topic when the idea is a generic tip; hold if all are."""
    from engine.agents import obviousness_gate

    tried = list(history)
    for _ in range(max_replans + 1):
        obvious, why = obviousness_gate.judge(models, episode)
        if not obvious:
            return episode, plan
        topic_id = str((plan.get('topic') or {}).get('id') or '')
        print(f'[Obviousness] Long-form topic {topic_id or "?"} rejected: {why}', flush=True)
        if len(tried) - len(history) >= max_replans:
            break
        tried = tried + [{'topic_id': topic_id, 'title': str(episode.get('title') or '')}]
        plan = plan_longform_episode(tried, cfg, analytics_state=analytics_state)
        episode = draft(history, cfg, models, feedback, plan=plan, analytics_state=analytics_state)
    raise RuntimeError(f'Episode held: every planned idea was a generic money tip. Last verdict: {why}')


def generate_longform_bundle(
    cfg: dict,
    models: dict,
    bundle_dir: Path,
    *,
    tier: str = 'auto',
    slot: str = 'auto',
    thumb_archetype: str | None = None,
    sample: bool = False,
    respect_slot_dedup: bool = False,
    history_path: Path = HISTORY,
    analytics_state_path: Path = DEFAULT_ANALYTICS_STATE_PATH,
) -> dict | None:
    """Generate a verified 16:9 weekly episode + 1280x720 thumbnail bundle without uploading."""
    bundle_dir = Path(bundle_dir)
    bundle_dir.mkdir(parents=True, exist_ok=True)
    video_out = bundle_dir / 'video.mp4'
    thumb_out = bundle_dir / 'thumbnail.png'
    meta_out = bundle_dir / 'metadata.json'
    arch_override = None if thumb_archetype in (None, '', 'auto') else thumb_archetype

    if sample:
        info = render_sample_longform_preview(
            cfg,
            video_out,
            tier=tier,
            thumbnail_path=thumb_out,
            thumb_archetype=arch_override,
        )
        history = json.loads(history_path.read_text(encoding='utf8')) if history_path.exists() else [{'video_id': 'seed', 'title': 'Seed'}]
        analytics_state = load_analytics_state(analytics_state_path)
        plan = plan_longform_episode(history, cfg, analytics_state=analytics_state, tier=tier)
        episode = build_sample_longform_episode(plan, cfg)
        kit = render_thumbnail_variant_kit(episode, cfg, bundle_dir, sample=True)
        if arch_override is not None:
            render_longform_thumbnail(episode, cfg, thumb_out, archetype=arch_override, history=history, sample=True)
        episode['chapters'] = info.get('chapters') or []
        episode['thumbnail_archetype'] = info.get('thumbnail_archetype', kit['primary_archetype'])
        episode['thumbnail_variant'] = info.get('thumbnail_variant', kit['primary_variant'])
        tele_src = Path(info['telemetry_path']) if info.get('telemetry_path') else None
        if tele_src and tele_src.exists() and tele_src != (bundle_dir / 'telemetry.json'):
            copyfile(tele_src, bundle_dir / 'telemetry.json')
            episode['_telemetry_path'] = str(bundle_dir / 'telemetry.json')
        metadata = {
            'version': 1,
            'content_mode': 'longform',
            'video_format': 'long',
            'sample': True,
            'created_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
            'script': episode,
            'topic': plan.get('topic') or {},
            'longform_plan': {
                'week': datetime.now(timezone.utc).strftime('%G-W%V'),
                'slot': slot,
                'duration_tier': info.get('duration_tier', plan['duration_tier']),
                'pilot_id': plan.get('pilot_id', ''),
                'is_pilot': bool(plan.get('is_pilot')),
                'stages': plan.get('stages', []),
                'target_mid_sec': plan.get('target_mid_sec', 0),
            },
            'video_file': 'video.mp4',
            'thumbnail_file': 'thumbnail.png' if thumb_out.exists() else '',
            'thumbnail_variants': {
                k: Path(v['thumbnail_path']).name for k, v in (kit.get('variants') or {}).items()
            },
        }
        meta_out.write_text(json.dumps(metadata, indent=2) + '\n', encoding='utf8')
        return metadata

    history = json.loads(history_path.read_text(encoding='utf8')) if history_path.exists() else []
    analytics_state = load_analytics_state(analytics_state_path)
    plan = plan_longform_episode(history, cfg, analytics_state=analytics_state, tier=tier)
    now_utc = datetime.now(timezone.utc)
    week = now_utc.strftime('%G-W%V')
    enable_third = bool((cfg.get('longform') or {}).get('cadence', {}).get('enable_third_slot', False))
    resolved_slot = resolve_weekly_slot(now_utc, explicit_slot=slot, enable_third_slot=enable_third)
    slot_key = f'{week}-{resolved_slot}'
    if respect_slot_dedup and any(
        r.get('slot_key') == slot_key or (r.get('week') == week and r.get('slot', 'weekend') == resolved_slot)
        for r in history
    ):
        metadata = {
            'version': 1,
            'content_mode': 'longform',
            'video_format': 'long',
            'sample': False,
            'skipped_reason': f'already_published_slot:{week}:{resolved_slot}',
            'created_at': now_utc.isoformat(timespec='seconds'),
        }
        meta_out.write_text(json.dumps(metadata, indent=2) + '\n', encoding='utf8')
        return None

    ingest_youtube_analytics(longform_path=history_path)

    feedback = ''
    is_shipping_pilot = not history
    duration_range = (180, 240) if is_shipping_pilot else tuple(plan['duration_sec'])
    target_mid = 207 if is_shipping_pilot else plan['target_mid_sec']
    with TemporaryDirectory(prefix='marginofmath-longform-bundle-') as td:
        work = Path(td)
        for attempt in range(1):
            episode = draft(history, cfg, models, feedback, plan=plan, analytics_state=analytics_state)
            if history:
                episode, plan = _replace_obvious_episode(episode, plan, history, cfg, models, analytics_state, feedback)
            if not is_shipping_pilot and plan.get('duration_tier') != 'standard_4_5m':
                ep_scenes = episode.get('scenes') or []
                ep_words = sum(len(str(sc.get('spoken_text') or '').split()) for sc in ep_scenes if isinstance(sc, dict))
                if len(ep_scenes) < 12 or ep_words < 950:
                    episode = _auto_repair_longform_episode(episode, plan)
            align_spoken_vs_chart_metrics(episode.get('scenes') or [])
            closing = closing_line(cfg['outro'], ' '.join(s['spoken_text'] for s in episode['scenes']), script_data=episode)
            episode['scenes'][-1]['spoken_text'] += ' ' + closing
            try:
                render(
                    episode, cfg, models, work, video_out, is_shipping_pilot,
                    duration_range=duration_range, target_mid_sec=target_mid,
                    telemetry_path=bundle_dir / 'telemetry.json',
                )
                break
            except PacingError as exc:
                if is_shipping_pilot or attempt == 0:
                    raise
                feedback = '\nMeasured pacing correction: ' + str(exc)

    kit = render_thumbnail_variant_kit(episode, cfg, bundle_dir, sample=False)
    if arch_override is not None:
        render_longform_thumbnail(episode, cfg, thumb_out, archetype=arch_override, history=history, sample=False)
    else:
        episode['thumbnail_archetype'] = kit['primary_archetype']
        episode['thumbnail_variant'] = kit['primary_variant']
    metadata = {
        'version': 1,
        'content_mode': 'longform',
        'video_format': 'long',
        'sample': False,
        'created_at': now_utc.isoformat(timespec='seconds'),
        'script': episode,
        'topic': plan.get('topic') or {},
        'longform_plan': {
            'week': week,
            'slot': resolved_slot,
            'duration_tier': plan['duration_tier'],
            'pilot_id': plan.get('pilot_id', ''),
            'is_pilot': bool(plan.get('is_pilot')),
            'stages': plan['stages'],
            'target_mid_sec': plan['target_mid_sec'],
        },
        'video_file': 'video.mp4',
        'thumbnail_file': 'thumbnail.png' if thumb_out.exists() else '',
        'thumbnail_variants': {
            k: Path(v['thumbnail_path']).name for k, v in (kit.get('variants') or {}).items()
        },
    }
    meta_out.write_text(json.dumps(metadata, indent=2) + '\n', encoding='utf8')
    return metadata


def main():
    parser = argparse.ArgumentParser(description='Render or publish a Margin of Math long-form episode.')
    parser.add_argument('--publish', action='store_true', help='Publish scheduled episode to YouTube.')
    parser.add_argument('--preview', type=Path, metavar='MP4', default=None,
                        help='Save local long-form preview MP4 without uploading to YouTube.')
    parser.add_argument('--sample', action='store_true',
                        help='Render a zero-API-cost local long-form sample preview without uploading.')
    parser.add_argument('--tier', choices=['auto', 'standard_4_5m', 'extended_7_9m', 'pilot_8_9m'], default='auto',
                        help='Long-form duration tier (auto obeys conditional 4-5m vs 7-9m/pilot rules).')
    parser.add_argument('--palette', choices=['warm_ivory', 'cobalt_ivory'], default=None,
                        help='Override palette variant (warm_ivory or cobalt_ivory).')
    parser.add_argument('--thumbnail', type=Path, default=None, help='Optional output path for 1280x720 thumbnail PNG.')
    parser.add_argument('--thumb-archetype', choices=['auto', *THUMBNAIL_ARCHETYPES], default='auto',
                        help='Optional 1280x720 thumbnail archetype override (default: weighted CTR experiment).')
    parser.add_argument('--plan-only', action='store_true', help='Print resolved conditional/pilot long-form plan and exit.')
    parser.add_argument('--slot', choices=['auto', 'midweek', 'bonus', 'weekend'], default='auto',
                        help='Target weekly release slot (Wed midweek, Sat weekend, or optional Mon bonus slot).')
    args = parser.parse_args()
    cfg = yaml.safe_load((THEME / 'theme.yaml').read_text(encoding='utf8'))
    if args.palette:
        cfg.setdefault('visuals', {})['palette_variant'] = args.palette
    arch_override = None if args.thumb_archetype == 'auto' else args.thumb_archetype
    if args.sample:
        out_mp4 = args.preview or Path('tmp/weekly-episode-sample.mp4')
        render_sample_longform_preview(
            cfg, out_mp4, tier=args.tier, thumbnail_path=args.thumbnail, thumb_archetype=arch_override,
        )
        return
    models = yaml.safe_load(Path('config/models.yaml').read_text())
    history = json.loads(HISTORY.read_text(encoding='utf8')) if HISTORY.exists() else []
    analytics_state = load_analytics_state(DEFAULT_ANALYTICS_STATE_PATH)
    plan = plan_longform_episode(history, cfg, analytics_state=analytics_state, tier=args.tier)
    if args.plan_only:
        print(json.dumps(plan, indent=2, ensure_ascii=False))
        return
    now_utc = datetime.now(timezone.utc)
    week = now_utc.strftime('%G-W%V')
    enable_third = bool((cfg.get('longform') or {}).get('cadence', {}).get('enable_third_slot', False))
    slot = resolve_weekly_slot(now_utc, explicit_slot=args.slot, enable_third_slot=enable_third)
    if args.publish and any(r.get('week') == week and r.get('slot', 'weekend') == slot for r in history):
        return
    if args.publish:
        ingest_youtube_analytics(longform_path=HISTORY)
    with TemporaryDirectory() as td:
        work = Path(td)
        output = (work / 'weekly-episode.mp4') if args.publish else (args.preview or Path('tmp/weekly-episode.mp4'))
        feedback = ''
        is_shipping_pilot = not history
        duration_range = (180, 240) if is_shipping_pilot else tuple(plan['duration_sec'])
        target_mid = 207 if is_shipping_pilot else plan['target_mid_sec']
        for attempt in range(1):
            episode = draft(history, cfg, models, feedback, plan=plan, analytics_state=analytics_state)
            if not is_shipping_pilot and plan.get('duration_tier') != 'standard_4_5m':
                ep_scenes = episode.get('scenes') or []
                ep_words = sum(len(str(sc.get('spoken_text') or '').split()) for sc in ep_scenes if isinstance(sc, dict))
                if len(ep_scenes) < 12 or ep_words < 950:
                    episode = _auto_repair_longform_episode(episode, plan)
            align_spoken_vs_chart_metrics(episode.get('scenes') or [])
            closing = closing_line(cfg['outro'], ' '.join(s['spoken_text'] for s in episode['scenes']), script_data=episode)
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
                if is_shipping_pilot or attempt == 0:
                    raise
                feedback = '\nMeasured pacing correction: ' + str(exc)
        if not args.publish:
            thumb_out = args.thumbnail or output.with_name(f'{output.stem}-thumb.png')
            render_longform_thumbnail(episode, cfg, thumb_out, archetype=arch_override)
            print(
                f"Long-form preview rendered: {output} (thumb={thumb_out}, "
                f"archetype={episode.get('thumbnail_archetype')})",
                flush=True,
            )
            return
        if args.publish:
            from engine.agents.uploader_agent import upload_video
            cfg['publishing']['description_hashtags'] = [
                t for t in cfg['publishing']['description_hashtags'] if t.casefold() != '#shorts'
            ]
            thumb_path = render_longform_thumbnail(episode, cfg, work / 'thumbnail.png', archetype=arch_override)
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
                thumbnail_archetype=episode.get('thumbnail_archetype', ''),
                thumbnail_variant=episode.get('thumbnail_variant', ''),
                description=episode.get('description', ''),
                tags=episode.get('tags', []),
                chapters=episode.get('chapters', []),
            ))
            HISTORY.write_text(json.dumps(history, indent=2) + '\n', encoding='utf8')


if __name__ == '__main__':
    main()
