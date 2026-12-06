"""Named motion recipes (ShotCraft / paper-cut editorial) and per-act Warm Ivory background shifts."""
from pathlib import Path
import re
from typing import Any

from PIL import ImageDraw

from engine.agents.strategy_store import (
    DEFAULT_STRATEGY_WEIGHTS_PATH,
    VISUAL_RECIPES,
    load_strategy_weights,
    weighted_choice_from_weights,
)
from engine.renderer.design_tokens import (
    cubic_bezier_ease,
    surface_tokens,
)

SHOT_RECIPES = (
    'card-stack',
    'deck-deal-fly-in',
    'directional-paper-wipe',
    'math-focus',
    'payoff-hold',
)

DEFAULT_RECIPE_BY_ROLE = {
    'hook': 'deck-deal-fly-in',
    'escalation': 'card-stack',
    'pause': 'directional-paper-wipe',
    'revelation': 'math-focus',
    'payoff': 'payoff-hold',
    'outro': 'card-stack',
}


def resolve_shot_recipe(beat_or_role, explicit_recipe: str | None = None) -> str:
    """Return a valid named shot recipe for a beat or story role."""
    if explicit_recipe in SHOT_RECIPES:
        return explicit_recipe
    if isinstance(beat_or_role, dict):
        rec = beat_or_role.get('shot_recipe')
        if rec in SHOT_RECIPES:
            return rec
        role = beat_or_role.get('story_role')
    else:
        role = beat_or_role
    return DEFAULT_RECIPE_BY_ROLE.get(role, 'card-stack')


def act_backdrop_colors(shot_role: str | None, pal: dict) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """Shift Warm Editorial Ivory canvas tone subtly per narrative act."""
    base_top = pal['bg_top']
    base_bot = pal['bg_bot']
    shifts = {
        'hook': ((0, 0, 0), (2, 1, 0)),
        'escalation': ((0, -2, -5), (-2, -5, -10)),
        'pause': ((-3, -3, -4), (-5, -5, -6)),
        'revelation': ((-4, 0, -2), (-8, -1, -3)),
        'payoff': ((0, -1, -4), (-1, -3, -9)),
        'outro': ((0, 0, -2), (-2, -2, -6)),
    }
    dt, db = shifts.get(shot_role or '', ((0, 0, 0), (0, 0, 0)))
    top = tuple(max(0, min(255, c + d)) for c, d in zip(base_top, dt))
    bot = tuple(max(0, min(255, c + d)) for c, d in zip(base_bot, db))
    return top, bot


def deck_deal_offset(index: int, elapsed: float, duration: float = 0.34) -> tuple[int, int]:
    """Compute staggered left/right fly-in offset for 'deck-deal-fly-in' cards."""
    age = max(0.0, elapsed - index * 0.12)
    u = cubic_bezier_ease(age / max(0.05, duration))
    direction = -1 if index % 2 == 0 else 1
    dx = round(direction * 54 * (1.0 - u))
    dy = round(22 * (1.0 - u))
    return dx, dy


def draw_paper_cutout_prop(draw: ImageDraw.ImageDraw, theme_cfg: dict, recipe: str,
                           shot_role: str | None, stage_box: tuple[int, int, int, int],
                           elapsed: float, span: float) -> None:
    """Draw subtle ShotCraft paper-cutout editorial transitions with zero decorative meta-stamps or rings."""
    tok = surface_tokens('light', theme_cfg)
    sx0, sy0, sx1, sy1 = stage_box

    if recipe == 'directional-paper-wipe' and elapsed < 0.45:
        u = cubic_bezier_ease(elapsed / 0.45)
        wipe_w = round((sx1 - sx0) * (1.0 - u) * 0.24)
        if wipe_w > 8:
            draw.polygon(
                [(sx1 - wipe_w, sy0), (sx1, sy0), (sx1, sy1), (sx1 - wipe_w + 22, sy1)],
                fill=tok['bg_alt'], outline=tok['border'],
            )
    elif recipe == 'math-focus' and elapsed < 0.40:
        u = cubic_bezier_ease(elapsed / 0.40)
        rule_w = round(120 * u)
        if rule_w > 6:
            draw.line((sx1 - rule_w, sy0 + 6, sx1, sy0 + 6), fill=tok['border'], width=1)


def select_visual_recipe(
    beats: list[dict],
    *,
    requested_recipe: str | None = None,
    weights_path: Path = DEFAULT_STRATEGY_WEIGHTS_PATH,
) -> str:
    """Select an editorial visual_recipe honoring explicit props and clamped strategy_weights.json."""
    for beat in beats:
        if not isinstance(beat, dict):
            continue
        if beat.get('bag_offers'):
            return 'shelf_props'
        chart = beat.get('chart')
        if isinstance(chart, dict):
            if chart.get('receipt'):
                return 'receipt_breakdown'
            if chart.get('curve_a') or chart.get('curve_b'):
                return 'animated_curve'
            if chart.get('comparison_cards'):
                return 'comparison_cards'
    if requested_recipe in VISUAL_RECIPES:
        return requested_recipe
    weights = load_strategy_weights(weights_path).get('weights', {}).get('visual_recipe', {})
    if any(isinstance(b, dict) and b.get('scene') == 'grocery_aisle' for b in beats):
        options = ['shelf_props', 'comparison_cards']
        return weighted_choice_from_weights(options, weights)
    return weighted_choice_from_weights(list(VISUAL_RECIPES), weights)


def synthesize_curves_from_chart(chart: dict) -> tuple[list[float], list[float]]:
    """Derive 4-point monotonic curves from two chart comparison rows for animated_curve layout."""
    def _num(raw: Any) -> float | None:
        cleaned = re.sub(r'[^0-9.\-]', '', str(raw or ''))
        if not cleaned:
            return None
        try:
            return abs(float(cleaned))
        except ValueError:
            return None

    rows = chart.get('rows') or []
    v_a = _num(rows[0].get('value')) if len(rows) > 0 and isinstance(rows[0], dict) else None
    v_b = _num(rows[1].get('value')) if len(rows) > 1 and isinstance(rows[1], dict) else None
    a_end = v_a if v_a is not None and v_a > 0 else 1.0
    b_end = v_b if v_b is not None and v_b > 0 else round(a_end * 1.25, 2)
    base = max(0.1, min(a_end, b_end) * 0.45)
    curve_a = [round(base + (a_end - base) * p, 2) for p in (0.0, 0.25, 0.60, 1.0)]
    curve_b = [round(base + (b_end - base) * p, 2) for p in (0.0, 0.35, 0.72, 1.0)]
    return curve_a, curve_b
