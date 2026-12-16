from pathlib import Path
from PIL import Image, ImageDraw
import yaml

from engine.renderer.audio_mixer import normalize_tts_text
from engine.renderer.charts import _clean_axis_max, _sanitize_chart_text, render_chart_image
from engine.renderer.compositor import (
    _draw_comparison,
    _draw_ivory_backdrop,
    _draw_karaoke_caption,
    _split_clash_anchor,
)
from engine.weekly_episode import _draw_landscape_caption, _scene_to_chart_spec


def _load_theme():
    return yaml.safe_load(Path("config/themes/money_psychology/theme.yaml").read_text(encoding="utf-8"))


def test_full_bleed_ivory_backdrop_and_cursor_y_breakdown_card():
    cfg = _load_theme()
    canvas = Image.new("RGBA", (1080, 1920), (0, 0, 0, 255))
    draw = ImageDraw.Draw(canvas, "RGBA")
    _draw_ivory_backdrop(draw, 1080, 1920)
    # Zero black vertical strip along x=0
    for y in (0, 400, 960, 1500, 1919):
        assert canvas.getpixel((0, y))[:3] == (244, 241, 234)

    chart = {
        "title": "COST PER 100 G",
        "equations": ["$6 / 3 portions", "$10 / 4 portions"],
        "rows": [
            {"label": "300 g bag", "value": "$2.00"},
            {"label": "400 g bag", "value": "$2.50"},
        ],
    }
    _draw_comparison(
        draw, cfg, chart, (97, 310, 983, 730), elapsed=1.5, shot_role="payoff",
    )
    assert canvas.size == (1080, 1920)


def test_kinetic_caption_pill_renders_in_short_and_longform():
    cfg = _load_theme()
    short_img = Image.new("RGB", (1080, 1920), "#F4F1EA")
    _draw_karaoke_caption(
        ImageDraw.Draw(short_img),
        cfg,
        "divide by weight",
        [
            {"word": "divide", "start": 0.0, "end": 0.3},
            {"word": "by", "start": 0.3, "end": 0.5},
            {"word": "weight", "start": 0.5, "end": 0.9},
        ],
        0.35,
        (90, 1401, 990, 1531),
        canvas_w=1080,
    )
    # Dark pill rendered at y=74% (1421)
    assert short_img.getpixel((540, 1466)) != (244, 241, 234)

    lf_img = Image.new("RGB", (1920, 1080), "#F4F1EA")
    _draw_landscape_caption(
        ImageDraw.Draw(lf_img),
        cfg,
        {
            "text": "check the total",
            "words": [
                {"word": "check", "start": 0.0, "end": 0.3},
                {"word": "the", "start": 0.3, "end": 0.5},
                {"word": "total", "start": 0.5, "end": 0.9},
            ],
        },
        0.35,
    )
    assert lf_img.getpixel((960, 950)) != (244, 241, 234)


def test_clean_axis_ticks_reconciled_math_and_operator_sanitization():
    cfg = _load_theme()
    # Axis max rounds to clean multiples divisible by 4 (never 512 / 1024 / 20.48)
    assert _clean_axis_max(512.0) == 600.0
    assert _clean_axis_max(20.48) == 24.0
    assert _clean_axis_max(1024.0) == 1200.0

    assert _sanitize_chart_text("Option A != Option B <= $500") == "Option A vs. Option B at most $500"

    spec = _scene_to_chart_spec({
        "heading": "Pay Early vs Keep Cash",
        "evidence": "Pay $4,000 vs Keep $6,000",
        "spoken_text": "Paying $4,000 early versus keeping $6,000 cash.",
        "chart_type": "versus_dossier",
    })
    assert spec["delta_callout"] == "$2,000 NET DIFFERENCE"
    cards = spec["comparison_cards"]
    assert cards[0]["tone"] == "gain"
    assert cards[1]["tone"] == "loss"

    rendered = render_chart_image(cfg, spec, 1080, 640, elapsed=1.0)
    assert rendered.size == (1080, 640)


def test_unit_label_formatting_and_pre_tts_homophone_cleanup():
    ctx_a, anc_a = _split_clash_anchor("300 g for $6")
    ctx_b, anc_b = _split_clash_anchor("400 g for $10")
    assert ctx_a == "300g" and anc_a == "$6"
    assert ctx_b == "400g" and anc_b == "$10"

    cleaned = normalize_tts_text(
        "At for percent, for thousand in a forward liquidity trap costs 24% cent or $335 overdrafts on 300 g portions."
    )
    assert "four percent" in cleaned
    assert "four thousand" in cleaned
    assert "four-word liquidity trap" in cleaned
    assert "twenty-four percent" in cleaned
    assert "three 35-dollar overdrafts" in cleaned
    assert "three 100-gram portions" in cleaned
