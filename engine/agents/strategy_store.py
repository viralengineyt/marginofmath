"""Shared taxonomy, upload-time feature tagging, strategy weights, and immutable brand guardrails."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import random
import re
from typing import Any

from engine.agents.script_packaging_rules import has_banned_meta_label

DEFAULT_ANALYTICS_STATE_PATH = Path('analytics_state.json')
DEFAULT_STRATEGY_WEIGHTS_PATH = Path('strategy_weights.json')
DEFAULT_LEARNED_RULES_PATH = Path('config/learned_edit_rules.md')
AUTO_QA_RULES_HEADER = '## Auto-Learned Video QA Rules'
PERF_SECTION_HEADER = '## Performance Loop Observations'
AUTO_QA_RULES_CAP = 40

TOPIC_PILLARS: tuple[str, ...] = (
    'compounding',
    'inflation_drag',
    'unit_price_math',
    'hidden_fees',
    'savings_vs_investing',
    'behavioral_trap',
)

HOOK_PATTERNS: tuple[str, ...] = (
    'binary_choice_question',
    'contrarian_claim',
    'numeric_paradox',
    'hidden_cost_reveal',
)

VISUAL_RECIPES: tuple[str, ...] = (
    'comparison_cards',
    'shelf_props',
    'animated_curve',
    'receipt_breakdown',
)

THUMBNAIL_ARCHETYPES: tuple[str, ...] = (
    'split_contrast',
    'bold_number_prop',
    'triptych_arc',
    'diegetic_meter',
)

THUMBNAIL_ARCHETYPE_ALIASES: dict[str, str] = {
    'stake_callout': 'bold_number_prop',
    'three_panel_arc': 'triptych_arc',
    'meter_verdict': 'diegetic_meter',
    'receipt_shock': 'bold_number_prop',
    'split_paradox': 'split_contrast',
    'cash_leak_ledger': 'triptych_arc',
}


def normalize_thumbnail_archetype(raw: str | None) -> str:
    """Normalize a thumbnail archetype name (including legacy aliases) to canonical THUMBNAIL_ARCHETYPES."""
    key = (raw or '').strip()
    mapped = THUMBNAIL_ARCHETYPE_ALIASES.get(key, key)
    return mapped if mapped in THUMBNAIL_ARCHETYPES else ''

WEIGHT_FLOOR = 0.15
WEIGHT_CEILING = 0.45
MIN_SAMPLE_THRESHOLD = 3
BASELINE_WINDOW_DAYS = 30
MATURE_MIN_AGE_HOURS = 24
MAX_PERFORMANCE_OBSERVATIONS = 8
YPP_TARGET_WATCH_HOURS = 4000.0
YPP_TARGET_DATE = '2027-02-01'
BASELINE_THUMBNAIL_CTR_PCT = 1.49
MIN_THUMBNAIL_IMPRESSIONS = 100
OUTLIER_ENGAGED_MULTIPLIER = 2.5
OUTLIER_STAYED_TO_WATCH_PCT = 45.0
OUTLIER_THUMBNAIL_CTR_PCT = 4.5

DEFAULT_PROVEN_CHANNEL_WINNERS: dict[str, dict[str, Any]] = {
    'bulk_buy_unit_price': {
        'topic_ids': ['money-12', 'money-52'],
        'topic_pillar': 'unit_price_math',
        'engaged_views': 199,
        'apv_pct': 59.1,
        'score_multiplier': 1.5,
    },
    'low_apr_debt_vs_cash_buffer': {
        'topic_ids': ['money-01', 'money-24'],
        'topic_pillar': 'savings_vs_investing',
        'engaged_views': 120,
        'ctr_pct': 6.38,
        'score_multiplier': 1.45,
    },
    'true_hourly_wage_commute': {
        'topic_ids': ['money-35', 'money-28'],
        'topic_pillar': 'hidden_fees',
        'engaged_views': 95,
        'stayed_to_watch_pct': 44.6,
        'score_multiplier': 1.4,
    },
    'zero_apr_bnpl_installment_trap': {
        'topic_ids': ['money-03', 'money-44'],
        'topic_pillar': 'hidden_fees',
        'engaged_views': 62,
        'apv_pct': 73.9,
        'score_multiplier': 1.35,
    },
    'hysa_vs_inflation_drag': {
        'topic_ids': ['money-19', 'money-20'],
        'topic_pillar': 'inflation_drag',
        'stayed_to_watch_pct': 57.7,
        'score_multiplier': 1.25,
    },
}

# Immutable visual, character, and cadence guardrails that the self-updater may never modify.
LOCKED_GUARDRAILS: dict[str, Any] = {
    'resolution': [1080, 1920],
    'instagram_3_4_center_safe': [1080, 1440],
    'full_bleed': True,
    'palette': {
        'canvas': '#FAF9F5',
        'surface': '#F0EEE6',
        'ink': '#1F1E1D',
        'deep_slate': '#16202A',
        'terracotta': '#D97757',
        'teal': '#2A8C82',
        'gold': '#E0A938',
    },
    'finley_rig_asset': 'assets/finley_character_sheet.png',
    'finley_choreography': 'center_hook -> ease_left_explanation -> ease_center_outro',
    'captions': '2_3_word_highlighted_gold_active',
    'banned_meta_stamps': [
        'LEDGER',
        'VERIFIED',
        'THE MATH',
        'THE CATCH',
        'HOOK -> TRAP -> MATH -> PAYOFF',
    ],
    'publishing_schedule_ist': {
        'shorts_per_day': 3,
        'shorts_times_ist': ['08:00', '16:00', '00:00'],
        'longform_per_week': 2,
        'longform_days_ist': ['Wed 20:47', 'Sat 20:47'],
    },
}

_TOPIC_PILLAR_MAP: dict[str, str] = {
    'shipping-threshold': 'hidden_fees',
    'recovery-base': 'compounding',
    'money-01': 'savings_vs_investing',
    'money-02': 'savings_vs_investing',
    'money-03': 'hidden_fees',
    'money-04': 'hidden_fees',
    'money-05': 'savings_vs_investing',
    'money-06': 'hidden_fees',
    'money-07': 'hidden_fees',
    'money-08': 'savings_vs_investing',
    'money-09': 'behavioral_trap',
    'money-10': 'behavioral_trap',
    'money-11': 'unit_price_math',
    'money-12': 'unit_price_math',
    'money-13': 'behavioral_trap',
    'money-14': 'hidden_fees',
    'money-15': 'hidden_fees',
    'money-16': 'unit_price_math',
    'money-17': 'compounding',
    'money-18': 'inflation_drag',
    'money-19': 'inflation_drag',
    'money-20': 'inflation_drag',
    'money-21': 'compounding',
    'money-22': 'compounding',
    'money-23': 'compounding',
    'money-24': 'savings_vs_investing',
    'money-25': 'savings_vs_investing',
    'money-26': 'hidden_fees',
    'money-27': 'savings_vs_investing',
    'money-28': 'hidden_fees',
    'money-29': 'hidden_fees',
    'money-30': 'hidden_fees',
    'money-31': 'savings_vs_investing',
    'money-32': 'behavioral_trap',
    'money-33': 'inflation_drag',
    'money-34': 'savings_vs_investing',
    'money-35': 'hidden_fees',
    'money-36': 'hidden_fees',
    'money-37': 'compounding',
    'money-38': 'savings_vs_investing',
    'money-39': 'behavioral_trap',
    'money-40': 'savings_vs_investing',
    'money-41': 'behavioral_trap',
    'money-42': 'behavioral_trap',
    'money-43': 'behavioral_trap',
    'money-44': 'behavioral_trap',
    'money-45': 'behavioral_trap',
    'money-46': 'behavioral_trap',
    'money-47': 'behavioral_trap',
    'money-48': 'behavioral_trap',
    'money-49': 'compounding',
    'money-50': 'savings_vs_investing',
    'money-51': 'savings_vs_investing',
    'money-52': 'unit_price_math',
    'money-53': 'savings_vs_investing',
    'money-54': 'savings_vs_investing',
    'money-55': 'behavioral_trap',
    'money-56': 'behavioral_trap',
}


def atomic_write_text(path: Path, content: str) -> None:
    """Atomically write text to a file via a temporary sibling file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(content, encoding='utf-8')
    tmp.replace(path)


def atomic_write_json(path: Path, payload: Any) -> None:
    """Atomically write formatted JSON to disk."""
    atomic_write_text(path, json.dumps(payload, indent=2, ensure_ascii=False) + '\n')


def load_json_safe(path: Path, default: Any) -> Any:
    """Load JSON safely, returning a fallback if missing or corrupted."""
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return default


def clamp_weight(value: float, floor: float = WEIGHT_FLOOR, ceiling: float = WEIGHT_CEILING) -> float:
    """Clamp a sampling weight inside safe [floor, ceiling] bounds."""
    return round(max(floor, min(ceiling, float(value))), 4)


def default_strategy_weights() -> dict[str, Any]:
    """Return balanced initial strategy weights clamped inside [WEIGHT_FLOOR, WEIGHT_CEILING]."""
    return {
        'version': 1,
        'updated_at': None,
        'guardrails': {
            'weight_floor': WEIGHT_FLOOR,
            'weight_ceiling': WEIGHT_CEILING,
            'min_sample_threshold': MIN_SAMPLE_THRESHOLD,
            'baseline_window_days': BASELINE_WINDOW_DAYS,
            'mature_min_age_hours': MATURE_MIN_AGE_HOURS,
            'shorts_only_retention_scoring': True,
            'longform_scored_separately': True,
            'locked_brand_rules': True,
        },
        'scoring_weights': {
            'shorts': {
                'stayed_to_watch': 0.35,
                'engaged_views': 0.25,
                'early_and_overall_retention': 0.20,
                'subscriber_conversion_per_1k_engaged': 0.20,
            },
            'longform': {
                'average_view_duration': 0.40,
                'average_view_percentage': 0.30,
                'subscriber_conversion_per_1k_views': 0.20,
                'views': 0.10,
            },
        },
        'baseline': {
            'window_days': BASELINE_WINDOW_DAYS,
            'sample_count': 0,
            'mean_engaged_views': None,
            'mean_average_view_percentage': None,
            'mean_stayed_to_watch_rate': None,
            'mean_subs_per_1k_engaged': None,
        },
        'longform_baseline': {
            'window_days': BASELINE_WINDOW_DAYS,
            'sample_count': 0,
            'mean_views': None,
            'mean_average_view_duration_sec': None,
            'mean_average_view_percentage': None,
            'mean_subs_per_1k_views': None,
            'pilot_evaluation': None,
        },
        'weights': {
            'topic_pillar': {k: round(1.0 / len(TOPIC_PILLARS), 4) for k in TOPIC_PILLARS},
            'hook_pattern': {k: 0.25 for k in HOOK_PATTERNS},
            'visual_recipe': {k: 0.25 for k in VISUAL_RECIPES},
            'thumbnail_archetype': {k: 0.25 for k in THUMBNAIL_ARCHETYPES},
        },
        'diagnostics': {
            'topic_pillar': {},
            'hook_pattern': {},
            'visual_recipe': {},
            'thumbnail_archetype': {},
            'longform': {},
        },
        'thumbnail_experiments': {
            'baseline_ctr_pct': BASELINE_THUMBNAIL_CTR_PCT,
            'exploration_floor': WEIGHT_FLOOR,
            'min_impressions_threshold': MIN_THUMBNAIL_IMPRESSIONS,
            'archetypes': {},
        },
        'streak_winners': {
            'median_multiplier': 3.0,
            'shorts_median_views': None,
            'longform_median_views': None,
            'winners': [],
        },
        'proven_channel_winners': json.loads(json.dumps(DEFAULT_PROVEN_CHANNEL_WINNERS)),
        'outlier_cloning': {
            'engaged_views_multiplier': OUTLIER_ENGAGED_MULTIPLIER,
            'stayed_to_watch_pct_threshold': OUTLIER_STAYED_TO_WATCH_PCT,
            'thumbnail_ctr_pct_threshold': OUTLIER_THUMBNAIL_CTR_PCT,
            'shorts_median_engaged_views': None,
            'longform_median_engaged_views': None,
            'queue': [],
            'cross_format_queue': [],
        },
        'outlier_packaging_lock': {
            'active': False,
            'title_formula': None,
            'thumbnail_archetype': None,
            'source_video_id': None,
            'ctr_pct': None,
            'views_per_hour': None,
            'remaining_episodes': 0,
            'lock_episodes': 7,
            'locked_at': None,
        },
        'ypp_readiness': {
            'target_monetization_date': YPP_TARGET_DATE,
            'target_public_watch_hours': YPP_TARGET_WATCH_HOURS,
            'shorts_feed_counts_for_watch_hours': False,
            'qualified_longform_watch_hours': 0.0,
            'two_step_verification_studio_earn_tab': 'manual_check_required',
            'originality_non_repetitive_hygiene': True,
        },
    }


def load_strategy_weights(path: Path = DEFAULT_STRATEGY_WEIGHTS_PATH) -> dict[str, Any]:
    """Load strategy_weights.json with clamped defaults for every dimension."""
    base = default_strategy_weights()
    raw = load_json_safe(path, None)
    if not isinstance(raw, dict):
        return base
    if isinstance(raw.get('guardrails'), dict):
        base['guardrails'].update(raw['guardrails'])
    if isinstance(raw.get('scoring_weights'), dict):
        for fmt_key in ('shorts', 'longform'):
            if isinstance(raw['scoring_weights'].get(fmt_key), dict):
                base['scoring_weights'][fmt_key].update(raw['scoring_weights'][fmt_key])
    raw_weights = raw.get('weights') if isinstance(raw.get('weights'), dict) else {}
    for dim, keys in (
        ('topic_pillar', TOPIC_PILLARS),
        ('hook_pattern', HOOK_PATTERNS),
        ('visual_recipe', VISUAL_RECIPES),
        ('thumbnail_archetype', THUMBNAIL_ARCHETYPES),
    ):
        dim_map = raw_weights.get(dim) if isinstance(raw_weights.get(dim), dict) else {}
        if dim == 'thumbnail_archetype':
            normalized_dim: dict[str, Any] = {}
            for raw_k, raw_v in dim_map.items():
                nk = normalize_thumbnail_archetype(raw_k)
                if nk:
                    normalized_dim[nk] = raw_v
            dim_map = normalized_dim
        for k in keys:
            val = dim_map.get(k)
            if isinstance(val, (int, float)):
                base['weights'][dim][k] = clamp_weight(val)
    if isinstance(raw.get('baseline'), dict):
        base['baseline'].update(raw['baseline'])
    if isinstance(raw.get('longform_baseline'), dict):
        base['longform_baseline'].update(raw['longform_baseline'])
    if isinstance(raw.get('diagnostics'), dict):
        base['diagnostics'].update(raw['diagnostics'])
    if isinstance(raw.get('thumbnail_experiments'), dict):
        base['thumbnail_experiments'].update(raw['thumbnail_experiments'])
    if isinstance(raw.get('streak_winners'), dict):
        base['streak_winners'].update(raw['streak_winners'])
    if isinstance(raw.get('proven_channel_winners'), dict):
        base['proven_channel_winners'].update(raw['proven_channel_winners'])
    if isinstance(raw.get('outlier_cloning'), dict):
        base['outlier_cloning'].update(raw['outlier_cloning'])
    if isinstance(raw.get('outlier_packaging_lock'), dict):
        base['outlier_packaging_lock'].update(raw['outlier_packaging_lock'])
    if isinstance(raw.get('ypp_readiness'), dict):
        base['ypp_readiness'].update(raw['ypp_readiness'])
    if raw.get('updated_at'):
        base['updated_at'] = raw['updated_at']
    return base


def save_strategy_weights(payload: dict[str, Any], path: Path = DEFAULT_STRATEGY_WEIGHTS_PATH) -> None:
    """Persist clamped strategy_weights.json atomically."""
    weights = payload.get('weights', {})
    for dim in ('topic_pillar', 'hook_pattern', 'visual_recipe', 'thumbnail_archetype'):
        if isinstance(weights.get(dim), dict):
            weights[dim] = {k: clamp_weight(v) for k, v in weights[dim].items()}
    atomic_write_json(path, payload)


def infer_topic_pillar(
    topic_id: str = '',
    bucket: str = '',
    title: str = '',
    text: str = '',
) -> str:
    """Map a topic ID, bucket, or text into one of the canonical topic pillars."""
    tid = (topic_id or '').strip()
    if tid in _TOPIC_PILLAR_MAP:
        return _TOPIC_PILLAR_MAP[tid]

    blob = f'{bucket} {title} {text}'.casefold()
    if any(w in blob for w in ('inflation', 'purchasing power', 'nominal', 'real return', 'idle cash', 'gross raise')):
        return 'inflation_drag'
    if any(w in blob for w in ('unit price', 'per gram', 'per 100', 'bulk', 'bogo', 'shrinkflation', 'pack', 'oats', 'grams')):
        return 'unit_price_math'
    if any(w in blob for w in ('shipping', 'fee', 'checkout', 'delivery', 'subscription', 'commute', 'hourly', 'condo', 'deductible', 'installment', '0%')):
        return 'hidden_fees'
    if any(w in blob for w in ('compound', 'rule of 72', 'reinvest', 'starting small', 'restore', '50% down', '100% up', 'recovery')):
        return 'compounding'
    if any(w in blob for w in ('debt', 'apr', 'cash buffer', 'emergency fund', 'renting', 'buying', 'snowball', 'avalanche', 'saving', 'investing', 'liquidity')):
        return 'savings_vs_investing'
    return 'behavioral_trap'


def infer_hook_pattern(
    hook_text: str = '',
    choices: list[str] | None = None,
    title: str = '',
) -> str:
    """Classify an opening hook into a canonical hook pattern."""
    hook = (hook_text or '').strip()
    lower = f'{hook} {title}'.casefold()
    if any(w in lower for w in ('hidden', 'fee', 'shipping', 'subscription', 'quiet', 'commute', 'condo', 'cost extra', 'checkout')):
        return 'hidden_cost_reveal'
    if (choices and len(choices) >= 2) or '?' in hook and re.search(r'\b(?:or|which|vs\.?|versus)\b', hook, re.I):
        return 'binary_choice_question'
    if re.search(r'(?:\d+\s*%|percent|times|double|quarter|half|\$\d)', lower):
        if '?' in hook or any(w in lower for w in ('restore', 'illusion', 'doubles', 'cuts', 'actually')):
            return 'numeric_paradox'
    if '?' in hook:
        return 'binary_choice_question'
    return 'contrarian_claim'


def infer_visual_recipe(
    script_data: dict | None = None,
    topic: dict | None = None,
    scenes_used: list[str] | None = None,
) -> str:
    """Classify the primary visual layout recipe used in a Short or long-form video."""
    if isinstance(script_data, dict):
        explicit = script_data.get('visual_recipe')
        if explicit in VISUAL_RECIPES:
            return explicit
        beats = script_data.get('beats') or []
        for beat in beats:
            if isinstance(beat, dict) and beat.get('visual_recipe') in VISUAL_RECIPES:
                return beat['visual_recipe']
        for beat in beats:
            if isinstance(beat, dict) and beat.get('bag_offers'):
                return 'shelf_props'
        for beat in beats:
            chart = beat.get('chart') if isinstance(beat, dict) else None
            if isinstance(chart, dict):
                if chart.get('receipt'):
                    return 'receipt_breakdown'
                if chart.get('curve_a') or chart.get('curve_b'):
                    return 'animated_curve'
                if chart.get('comparison_cards'):
                    return 'comparison_cards'
        if any(isinstance(b, dict) and b.get('scene') == 'grocery_aisle' for b in beats):
            return 'shelf_props'
        if any(isinstance(b, dict) and isinstance(b.get('chart'), dict) and b['chart'].get('rows') for b in beats):
            return 'comparison_cards'

    if isinstance(topic, dict):
        target = topic.get('target_visual_recipe')
        if target in VISUAL_RECIPES:
            return target
        opening = topic.get('opening_scene', '')
        pillar = topic.get('topic_pillar') or infer_topic_pillar(
            topic.get('id', ''), topic.get('bucket', ''), topic.get('idea', '')
        )
        if opening == 'grocery_aisle' or pillar == 'unit_price_math':
            return 'shelf_props'
        if pillar in ('compounding', 'inflation_drag'):
            return 'animated_curve'
        if pillar == 'hidden_fees' and opening == 'checkout_counter':
            return 'receipt_breakdown'

    if scenes_used:
        if 'grocery_aisle' in scenes_used:
            return 'shelf_props'
        if 'checkout_counter' in scenes_used:
            return 'receipt_breakdown'

    return 'comparison_cards'


def weighted_choice_from_weights(
    options: list[str],
    weight_map: dict[str, float],
    rng: random.Random | None = None,
) -> str:
    """Sample deterministically/weighted from options using clamped strategy weights."""
    if not options:
        raise ValueError('Cannot sample from empty options.')
    if len(options) == 1:
        return options[0]
    picker = rng or random
    weights = [max(WEIGHT_FLOOR, float(weight_map.get(opt, 0.25))) for opt in options]
    return picker.choices(options, weights=weights, k=1)[0]


def get_active_outlier_packaging_lock(
    weights_path: Path = DEFAULT_STRATEGY_WEIGHTS_PATH,
) -> dict[str, Any] | None:
    """Return active outlier packaging lock if enabled with remaining_episodes > 0."""
    lock = load_strategy_weights(weights_path).get('outlier_packaging_lock')
    if not isinstance(lock, dict) or not lock.get('active'):
        return None
    if int(lock.get('remaining_episodes') or 0) <= 0:
        return None
    return dict(lock)


def consume_outlier_packaging_lock(
    weights_path: Path = DEFAULT_STRATEGY_WEIGHTS_PATH,
) -> dict[str, Any] | None:
    """Decrement remaining_episodes on an active outlier packaging lock and persist."""
    data = load_strategy_weights(weights_path)
    lock = data.get('outlier_packaging_lock')
    if not isinstance(lock, dict) or not lock.get('active'):
        return None
    rem = int(lock.get('remaining_episodes') or 0)
    if rem <= 0:
        lock['active'] = False
        save_strategy_weights(data, weights_path)
        return None
    lock['remaining_episodes'] = rem - 1
    if lock['remaining_episodes'] <= 0:
        lock['active'] = False
    save_strategy_weights(data, weights_path)
    return dict(lock)


def select_thumbnail_archetype(
    *,
    weights_path: Path = DEFAULT_STRATEGY_WEIGHTS_PATH,
    exclude_archetype: str | None = None,
    rng: random.Random | None = None,
) -> tuple[str, str]:
    """Sample a bounded long-form thumbnail archetype, honoring any active outlier packaging lock."""
    lock = get_active_outlier_packaging_lock(weights_path)
    if lock:
        locked_arch = normalize_thumbnail_archetype(str(lock.get('thumbnail_archetype') or ''))
        if locked_arch:
            return locked_arch, f'{locked_arch}_locked'
    weights = load_strategy_weights(weights_path).get('weights', {}).get('thumbnail_archetype', {})
    excluded = normalize_thumbnail_archetype(exclude_archetype)
    options = [a for a in THUMBNAIL_ARCHETYPES if a != excluded] or list(THUMBNAIL_ARCHETYPES)
    chosen = weighted_choice_from_weights(options, weights, rng=rng)
    return chosen, f'{chosen}_v1'


def default_analytics_state() -> dict[str, Any]:
    """Return initial structure for analytics_state.json."""
    return {
        'version': 1,
        'updated_at': None,
        'last_sync_status': 'never_run',
        'videos': [],
    }


def load_analytics_state(path: Path = DEFAULT_ANALYTICS_STATE_PATH) -> dict[str, Any]:
    """Load analytics_state.json safely."""
    base = default_analytics_state()
    raw = load_json_safe(path, None)
    if not isinstance(raw, dict):
        return base
    videos = raw.get('videos')
    if isinstance(videos, list):
        base['videos'] = [v for v in videos if isinstance(v, dict) and v.get('video_id')]
    base['updated_at'] = raw.get('updated_at')
    base['last_sync_status'] = raw.get('last_sync_status', 'never_run')
    return base


def save_analytics_state(state: dict[str, Any], path: Path = DEFAULT_ANALYTICS_STATE_PATH) -> None:
    """Persist analytics_state.json atomically."""
    state['updated_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
    atomic_write_json(path, state)


def normalize_video_format(raw_format: str | None, script_data: dict | None = None) -> str:
    """Normalize format strictly to 'short' or 'long'."""
    if raw_format in ('short', 'long'):
        return raw_format
    if raw_format in ('longform', 'weekly', 'landscape'):
        return 'long'
    if isinstance(script_data, dict) and 'scenes' in script_data and 'beats' not in script_data:
        return 'long'
    return 'short'


def record_video_upload(
    *,
    video_id: str,
    publish_timestamp: str,
    video_format: str,
    topic_pillar: str,
    hook_pattern: str,
    visual_recipe: str,
    duration_sec: float,
    title: str = '',
    topic_id: str = '',
    companion_video_id: str = '',
    duration_tier: str = '',
    pilot_id: str = '',
    thumbnail_archetype: str = '',
    thumbnail_variant: str = '',
    state_path: Path = DEFAULT_ANALYTICS_STATE_PATH,
) -> dict[str, Any]:
    """Upsert an uploaded video's immutable feature tags into analytics_state.json."""
    state = load_analytics_state(state_path)
    fmt = normalize_video_format(video_format)
    pillar = topic_pillar if topic_pillar in TOPIC_PILLARS else infer_topic_pillar(topic_id, '', title)
    hook = hook_pattern if hook_pattern in HOOK_PATTERNS else infer_hook_pattern(title=title)
    recipe = visual_recipe if visual_recipe in VISUAL_RECIPES else 'comparison_cards'

    existing = next((v for v in state['videos'] if v.get('video_id') == video_id), None)
    entry: dict[str, Any] = {
        'video_id': video_id,
        'publish_timestamp': publish_timestamp,
        'format': fmt,
        'topic_pillar': pillar,
        'hook_pattern': hook,
        'visual_recipe': recipe,
        'duration_sec': round(float(duration_sec or 0.0), 2),
        'title': title,
        'topic_id': topic_id,
        'metrics': existing.get('metrics') if isinstance(existing, dict) else None,
        'last_analytics_fetch': existing.get('last_analytics_fetch') if isinstance(existing, dict) else None,
    }
    if companion_video_id:
        entry['companion_video_id'] = companion_video_id
    elif isinstance(existing, dict) and existing.get('companion_video_id'):
        entry['companion_video_id'] = existing['companion_video_id']
    if duration_tier:
        entry['duration_tier'] = duration_tier
    elif isinstance(existing, dict) and existing.get('duration_tier'):
        entry['duration_tier'] = existing['duration_tier']
    if pilot_id:
        entry['pilot_id'] = pilot_id
    elif isinstance(existing, dict) and existing.get('pilot_id'):
        entry['pilot_id'] = existing['pilot_id']
    if thumbnail_archetype:
        entry['thumbnail_archetype'] = normalize_thumbnail_archetype(thumbnail_archetype) or thumbnail_archetype
    elif isinstance(existing, dict) and existing.get('thumbnail_archetype'):
        entry['thumbnail_archetype'] = normalize_thumbnail_archetype(existing['thumbnail_archetype']) or existing['thumbnail_archetype']
    if thumbnail_variant:
        entry['thumbnail_variant'] = thumbnail_variant
    elif isinstance(existing, dict) and existing.get('thumbnail_variant'):
        entry['thumbnail_variant'] = existing['thumbnail_variant']
    if existing is not None:
        existing.update(entry)
    else:
        state['videos'].append(entry)
    save_analytics_state(state, state_path)
    return entry


def sync_history_to_analytics_state(
    state_path: Path = DEFAULT_ANALYTICS_STATE_PATH,
    history_path: Path = Path('memory/history.json'),
    longform_path: Path = Path('memory/longform.json'),
) -> dict[str, Any]:
    """Backfill any previously uploaded videos from memory/*.json not yet tracked in analytics_state.json."""
    state = load_analytics_state(state_path)
    known = {v['video_id']: v for v in state['videos'] if v.get('video_id')}
    changed = False

    for item in load_json_safe(history_path, []) or []:
        if not isinstance(item, dict):
            continue
        vid = str(item.get('video_id', '')).strip()
        if not vid or vid in known:
            continue
        ts = item.get('publish_at') or item.get('created_at') or ''
        if not ts:
            continue
        title = str(item.get('title', '')).strip()
        topic_id = str(item.get('topic_id', '')).strip()
        bucket = str(item.get('bucket', '')).strip()
        hook_text = str(item.get('opening_hook', '')).strip()
        scenes = item.get('scenes_used') if isinstance(item.get('scenes_used'), list) else []
        entry = {
            'video_id': vid,
            'publish_timestamp': ts,
            'format': 'short',
            'topic_pillar': infer_topic_pillar(topic_id, bucket, title, hook_text),
            'hook_pattern': infer_hook_pattern(hook_text, title=title),
            'visual_recipe': infer_visual_recipe(scenes_used=scenes),
            'duration_sec': round(float(item.get('duration_sec') or 34.0), 2),
            'title': title,
            'topic_id': topic_id,
            'metrics': None,
            'last_analytics_fetch': None,
        }
        state['videos'].append(entry)
        known[vid] = entry
        changed = True

    for item in load_json_safe(longform_path, []) or []:
        if not isinstance(item, dict):
            continue
        vid = str(item.get('video_id', '')).strip()
        if not vid or vid in known:
            continue
        ts = item.get('publish_at') or item.get('created_at') or ''
        if not ts:
            continue
        title = str(item.get('title', '')).strip()
        topic_id = str(item.get('topic_id', '')).strip()
        entry = {
            'video_id': vid,
            'publish_timestamp': ts,
            'format': 'long',
            'topic_pillar': infer_topic_pillar(topic_id, '', title),
            'hook_pattern': infer_hook_pattern(title=title),
            'visual_recipe': 'receipt_breakdown' if 'shipping' in title.casefold() else 'comparison_cards',
            'duration_sec': round(float(item.get('duration_sec') or 210.0), 2),
            'title': title,
            'topic_id': topic_id,
            'metrics': None,
            'last_analytics_fetch': None,
        }
        if item.get('duration_tier'):
            entry['duration_tier'] = item['duration_tier']
        if item.get('pilot_id'):
            entry['pilot_id'] = item['pilot_id']
        if item.get('thumbnail_archetype'):
            entry['thumbnail_archetype'] = item['thumbnail_archetype']
        if item.get('thumbnail_variant'):
            entry['thumbnail_variant'] = item['thumbnail_variant']
        state['videos'].append(entry)
        known[vid] = entry
        changed = True

    if changed or not state_path.exists():
        save_analytics_state(state, state_path)
    return state


def observation_violates_guardrails(text: str) -> bool:
    """Ensure automated observations never emit banned meta-stamps or alter locked brand/schedule rules."""
    if has_banned_meta_label(text):
        return True
    lower = (text or '').casefold()
    forbidden_patterns = (
        r'change\s+palette',
        r'override\s+palette',
        r'disable\s+glasses',
        r'remove\s+glasses',
        r'change\s+resolution',
        r'add\s+sidebar',
        r'letterbox',
        r'subscribe\s+outro',
        r'change\s+schedule',
        r'3\s+shorts/day',
        r'2\s+long-form',
    )
    return any(re.search(pat, lower) for pat in forbidden_patterns)


def evaluate_ypp_readiness(
    analytics_state: dict[str, Any] | None = None,
    *,
    recent_scripts_path: Path = Path('memory/recent_scripts.json'),
    history_path: Path = Path('memory/history.json'),
    longform_path: Path = Path('memory/longform.json'),
    now: datetime | None = None,
) -> dict[str, Any]:
    """Evaluate pre-Feb 1 YPP readiness: qualified long-form watch hours, non-repetitive hygiene, and 2SV check."""
    ref_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    target_dt = datetime(2027, 2, 1, 0, 0, tzinfo=timezone.utc)
    days_remaining = max(0, (target_dt.date() - ref_now.date()).days)

    videos = (analytics_state or {}).get('videos') or []
    longform_minutes = 0.0
    longform_count = 0
    for item in videos:
        if item.get('format') != 'long':
            continue
        longform_count += 1
        m = item.get('metrics')
        if not isinstance(m, dict):
            continue
        mins = m.get('estimatedMinutesWatched')
        if mins is None and m.get('views') is not None and m.get('averageViewDuration') is not None:
            mins = float(m['views']) * float(m['averageViewDuration']) / 60.0
        if mins is not None:
            longform_minutes += max(0.0, float(mins))

    qualified_hours = round(longform_minutes / 60.0, 2)
    remaining_hours = round(max(0.0, YPP_TARGET_WATCH_HOURS - qualified_hours), 2)
    required_daily_hours = round(remaining_hours / max(1, days_remaining), 2)

    sprint_alert_hours = 3500.0
    sprint_target_date = '2027-01-18'
    sprint_dt = datetime(2027, 1, 18, 0, 0, tzinfo=timezone.utc)
    days_to_sprint = max(0, (sprint_dt.date() - ref_now.date()).days)
    sprint_remaining = round(max(0.0, sprint_alert_hours - qualified_hours), 2)
    sprint_alert_triggered = qualified_hours < sprint_alert_hours
    sprint_alert_message = (
        f'YPP SPRINT ALERT: {qualified_hours:.2f}/3,500.0 qualified long-form watch hours '
        f'({sprint_remaining:.2f}h remaining ahead of {sprint_target_date} lag-adjusted target; '
        f'{days_to_sprint}d left before Studio 5-day lag cutoff and 2027-02-01 doubling to 8,000h / 20M Shorts).'
        if sprint_alert_triggered
        else f'YPP SPRINT MILESTONE MET: {qualified_hours:.2f} >= 3,500.0 qualified long-form watch hours ahead of {sprint_target_date}.'
    )

    recent_entries = load_json_safe(recent_scripts_path, []) or []
    history_entries = load_json_safe(history_path, []) or []
    longform_entries = load_json_safe(longform_path, []) or []

    def _dup_count(items: list[Any]) -> int:
        titles = [
            str(r.get('title', '')).strip().casefold()
            for r in items
            if isinstance(r, dict) and str(r.get('title', '')).strip()
        ]
        return len(titles) - len(set(titles))

    duplicate_title_count = _dup_count(history_entries) + _dup_count(longform_entries) + _dup_count(recent_entries)
    meta_stamp_hits = sum(
        1
        for r in recent_entries
        if isinstance(r, dict) and (
            has_banned_meta_label(str(r.get('title', '')))
            or has_banned_meta_label(str(r.get('hook_line', '')))
            or has_banned_meta_label(str(r.get('closing_line', '')))
        )
    )
    originality_ok = duplicate_title_count == 0 and meta_stamp_hits == 0

    return {
        'target_date': YPP_TARGET_DATE,
        'days_remaining': days_remaining,
        'target_public_watch_hours': YPP_TARGET_WATCH_HOURS,
        'qualified_longform_watch_hours': qualified_hours,
        'remaining_watch_hours': remaining_hours,
        'required_daily_watch_hours': required_daily_hours,
        'sprint_alert_threshold_hours': sprint_alert_hours,
        'sprint_alert_target_date': sprint_target_date,
        'days_to_sprint_target': days_to_sprint,
        'sprint_alert_triggered': sprint_alert_triggered,
        'sprint_alert_message': sprint_alert_message,
        'longform_videos_tracked': longform_count,
        'shorts_feed_counts_for_watch_hours': False,
        'originality_non_repetitive_hygiene': {
            'passed': originality_ok,
            'duplicate_title_count': duplicate_title_count,
            'meta_stamp_hits': meta_stamp_hits,
        },
        'two_step_verification_studio_earn_tab': (
            'Manual check required: verify 2-Step Verification is enabled in YouTube Studio -> Earn tab before 2027-02-01.'
        ),
    }


def _normalize_rule_key(text: str) -> str:
    cleaned = re.sub(r'^\[[^\]]+\]\s*', '', (text or '').strip())
    cleaned = re.sub(r'^\*\*[^*]+:\*\*\s*', '', cleaned.strip())
    return re.sub(r'\s+', ' ', cleaned).strip().casefold()


def insert_before_perf_section(
    existing_text: str,
    block: str,
    *,
    perf_header: str = PERF_SECTION_HEADER,
) -> str:
    """Insert a markdown block immediately before PERF_SECTION_HEADER so performance observations stay isolated."""
    clean_block = (block or '').strip()
    if not clean_block:
        return existing_text
    if perf_header in existing_text:
        head, tail = existing_text.split(perf_header, 1)
        return head.rstrip() + '\n\n' + clean_block + '\n\n' + perf_header + tail
    return existing_text.rstrip() + '\n\n' + clean_block + '\n'


def _parse_auto_qa_section(text: str) -> tuple[str, list[str], str]:
    """Return (before_section, auto_qa_bullets, after_section) for AUTO_QA_RULES_HEADER."""
    if AUTO_QA_RULES_HEADER in text:
        before, rest = text.split(AUTO_QA_RULES_HEADER, 1)
        next_sec = re.search(r'^##\s+', rest, re.MULTILINE)
        if next_sec:
            sec_body = rest[:next_sec.start()]
            after = rest[next_sec.start():]
        else:
            sec_body = rest
            after = ''
    elif PERF_SECTION_HEADER in text:
        before, tail = text.split(PERF_SECTION_HEADER, 1)
        sec_body = ''
        after = PERF_SECTION_HEADER + tail
    else:
        before = text
        sec_body = ''
        after = ''
    bullets = [
        line.strip()[2:].strip()
        for line in sec_body.splitlines()
        if line.strip().startswith('- ') and line.strip()[2:].strip()
    ]
    return before.rstrip(), bullets, after.lstrip('\r\n')


def load_learned_edit_rules(
    rules_path: Path = DEFAULT_LEARNED_RULES_PATH,
    *,
    max_rules: int = AUTO_QA_RULES_CAP,
) -> list[str]:
    """Load deduplicated actionable rules from config/learned_edit_rules.md without touching GEMINI.md."""
    if not rules_path.exists():
        return []
    text = rules_path.read_text(encoding='utf-8')
    _, auto_bullets, _ = _parse_auto_qa_section(text)

    rules: list[str] = []
    seen: set[str] = set()
    # Prioritize newest auto-learned QA bullets first (stored oldest -> newest).
    for item in reversed(auto_bullets):
        key = _normalize_rule_key(item)
        if key and key not in seen:
            seen.add(key)
            rules.append(item)

    # Also extract concise Permanent Rule bullets from ## Active Rules (before PERF_SECTION_HEADER).
    active_part = text.split(PERF_SECTION_HEADER, 1)[0]
    for match in re.finditer(r'^\s*-\s*\*\*Permanent Rule:\*\*\s*(.+)$', active_part, re.MULTILINE):
        rule_txt = match.group(1).strip()
        key = _normalize_rule_key(rule_txt)
        if key and key not in seen:
            seen.add(key)
            rules.append(rule_txt)

    return rules[:max(1, int(max_rules))]


def format_learned_rules_prompt(
    rules_path: Path = DEFAULT_LEARNED_RULES_PATH,
    *,
    max_rules: int = 12,
    max_chars_per_rule: int = 240,
) -> str:
    """Format compact learned edit rules block suitable for script/motion prompts."""
    rules = load_learned_edit_rules(rules_path, max_rules=max_rules)
    if not rules:
        return ''
    lines = []
    for item in rules[:max_rules]:
        compact = re.sub(r'\s+', ' ', item).strip()
        if len(compact) > max_chars_per_rule:
            compact = compact[: max_chars_per_rule - 3].rstrip() + '...'
        lines.append(f'- {compact}')
    return '\n'.join(lines)


def append_auto_learned_qa_rules(
    new_rules: list[str],
    *,
    scope: str = 'Global',
    rules_path: Path = DEFAULT_LEARNED_RULES_PATH,
    max_rules: int = AUTO_QA_RULES_CAP,
) -> tuple[bool, list[str]]:
    """Deduplicate and append up to 40 auto-learned video QA rules BEFORE PERF_SECTION_HEADER."""
    if not new_rules:
        return False, []
    existing = (
        rules_path.read_text(encoding='utf-8')
        if rules_path.exists()
        else f'# @marginofmath Learned Edit Rules\n\n## Active Rules\n\n{PERF_SECTION_HEADER}\n'
    )
    before, bullets, after = _parse_auto_qa_section(existing)
    seen = {_normalize_rule_key(b) for b in bullets if _normalize_rule_key(b)}
    for line in before.splitlines():
        s = line.strip()
        if s.startswith('- '):
            seen.add(_normalize_rule_key(s[2:]))

    added: list[str] = []
    for raw in new_rules:
        cleaned = re.sub(r'\s+', ' ', str(raw or '').strip()).lstrip('- ').strip()
        if not cleaned or observation_violates_guardrails(cleaned):
            continue
        tagged = cleaned if cleaned.startswith('[') else f'[{scope}] {cleaned}'
        key = _normalize_rule_key(tagged)
        if key and key not in seen:
            seen.add(key)
            bullets.append(tagged)
            added.append(tagged)

    if not added:
        return False, []

    cap = max(1, int(max_rules))
    kept = bullets[-cap:]
    sec_lines = [
        AUTO_QA_RULES_HEADER,
        '<!-- Automated Gemini Vision video QA critiques; capped cleanly before performance loop observations. -->',
        *[f'- {b}' for b in kept],
    ]
    rebuilt = before + '\n\n' + '\n'.join(sec_lines) + '\n'
    if after:
        rebuilt += '\n' + after.rstrip() + '\n'
    atomic_write_text(rules_path, rebuilt)
    return True, added
