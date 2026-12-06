"""Named motion recipes (ShotCraft / paper-cut editorial) and per-act Warm Ivory background shifts."""
from PIL import ImageDraw

from engine.renderer.design_tokens import (
    cubic_bezier_ease,
    draw_tracked_text,
    fit_font,
    get_palette,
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
    """Draw subtle Lemo-style paper-cutout editorial transitions without circular progress rings or VERIFIED stamps."""
    pal = get_palette(theme_cfg)
    tok = surface_tokens('light', theme_cfg)
    sx0, sy0, sx1, sy1 = stage_box

    if recipe == 'directional-paper-wipe' and elapsed < 0.45:
        u = cubic_bezier_ease(elapsed / 0.45)
        wipe_w = round((sx1 - sx0) * (1.0 - u) * 0.28)
        if wipe_w > 8:
            draw.polygon(
                [(sx1 - wipe_w, sy0), (sx1, sy0), (sx1, sy1), (sx1 - wipe_w + 26, sy1)],
                fill=tok['bg_alt'], outline=tok['border'],
            )

    if recipe == 'card-stack':
        u = cubic_bezier_ease(elapsed / 0.32)
        dy = round(10 * (1.0 - u))
        px0, py0 = sx1 - 150, sy0 + 28 + dy
        for off in (8, 4):
            draw.rounded_rectangle((px0 + off, py0 + off, px0 + 132 + off, py0 + 78 + off),
                                   radius=12, fill=tok['shadow_soft'], outline=tok['border'], width=1)
        draw.rounded_rectangle((px0, py0, px0 + 132, py0 + 78),
                               radius=12, fill=tok['bg'], outline=tok['border'], width=2)
        draw.polygon([(px0 + 104, py0), (px0 + 132, py0 + 28), (px0 + 104, py0 + 28)],
                     fill=tok['bg_alt'], outline=tok['border'])
        label = 'COMPARE' if shot_role == 'escalation' else 'LEDGER'
        draw_tracked_text(draw, (px0 + 62, py0 + 44), label,
                          fit_font(draw, theme_cfg, label, 16, 108),
                          pal['terracotta'] if shot_role == 'escalation' else tok['teal'],
                          tracking=0.05, anchor='mm', uppercase=True)
