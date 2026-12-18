"""A Short whose script failed review on substance is held, not published."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import types
from unittest.mock import patch

import pytest
import yaml

for _mod in (
    "google",
    "google.genai",
    "google.genai.types",
    "google.oauth2",
    "google.oauth2.credentials",
    "googleapiclient",
    "googleapiclient.discovery",
    "googleapiclient.http",
):
    if _mod not in sys.modules:
        sys.modules[_mod] = types.ModuleType(_mod)
setattr(sys.modules["google"], "genai", sys.modules["google.genai"])
setattr(sys.modules["google.genai"], "types", sys.modules["google.genai.types"])
setattr(sys.modules["google.genai.types"], "GenerateContentConfig", lambda **kw: types.SimpleNamespace(**kw))
setattr(sys.modules["google.genai.types"], "ThinkingConfig", lambda **kw: types.SimpleNamespace(**kw))
setattr(sys.modules["google.oauth2.credentials"], "Credentials", object)
setattr(sys.modules["googleapiclient.discovery"], "build", lambda *a, **kw: None)
setattr(sys.modules["googleapiclient.http"], "MediaFileUpload", object)

from engine.agents.director_gate import GateResult
from engine.agents.review_hold import (
    ShortHeldForReview,
    is_blocking_review_rejection,
    is_real_review_rejection,
    should_hold_short,
)
from engine.agents.workflow_healer import classify_failure
from engine.orchestrator import generate_short_bundle
from engine.pipeline import DEFAULT_SAMPLE_SHORT_SCRIPT


STYLE_NOTES = [
    "The `margin_rule` fails the requirement to grammatically and rhythmically lead back into Beat 1's "
    "opening contradiction without a dead-stop period.",
    "`margin_rule` is incomplete: 'Margin Rule: calculate your worst-case annual cost, because' does not "
    "provide a crisp single-takeaway rule.",
    "Narration has 95 words. Target 108–142 words for a 45–55s everyday story-arc Short.",
    "Use this exact beat order: ['hook', 'escalation', 'pause', 'revelation', 'revelation', 'payoff'].",
]
BLOCKING_NOTES = [
    "The arithmetic is internally inconsistent: $7,200 net is $600/month, contradicting the opening promise.",
    "The payoff does not resolve the opening promise.",
    "Contains restricted phrase 'guaranteed'.",
    "The script names a bank in beat 3.",
]


@pytest.mark.parametrize("note", STYLE_NOTES)
def test_style_notes_never_hold(note):
    assert is_real_review_rejection(note)
    assert not is_blocking_review_rejection(note)
    assert should_hold_short({"approved": False, "critic_rejected": True, "review_reason": note}) == (False, "")


@pytest.mark.parametrize("note", BLOCKING_NOTES)
def test_substance_notes_hold(note):
    hold, msg = should_hold_short({"approved": False, "critic_rejected": True, "review_reason": note})
    assert hold
    assert msg.startswith("Short held:")


def test_unavailable_critic_or_writer_never_holds():
    for note in (
        "Script writer returned empty beats.",
        "Critic temporarily unavailable: HTTP 429",
        "Critic returned invalid JSON.",
    ):
        assert not is_real_review_rejection(note)
        assert not should_hold_short({"approved": False, "critic_rejected": False, "review_reason": note})[0]


def test_env_switch_restores_ship_anyway(monkeypatch):
    monkeypatch.setenv("SHORTS_SHIP_ON_REVIEW_FAIL", "1")
    assert not should_hold_short(
        {"approved": False, "critic_rejected": True, "review_reason": BLOCKING_NOTES[0]}
    )[0]


def test_healer_retries_a_held_short_once():
    plan = classify_failure(
        run_id="1",
        workflow_name="Daily Automated Short",
        log_text="RuntimeError... Short held: script review found a problem",
        has_bundle_artifact=False,
    )
    assert plan.action == "retry_transient"
    loop = classify_failure(
        run_id="1",
        workflow_name="Daily Automated Short",
        log_text="Short held: x",
        has_bundle_artifact=False,
        already_recovered=True,
    )
    assert loop.action == "skip"


def _run_bundle(tmp_path: Path, critic_reason: str):
    theme_cfg = yaml.safe_load(Path("config/themes/money_psychology/theme.yaml").read_text(encoding="utf-8"))
    models_cfg = yaml.safe_load(Path("config/models.yaml").read_text(encoding="utf-8"))
    script = json.loads(json.dumps(DEFAULT_SAMPLE_SHORT_SCRIPT))
    writes = {"n": 0}

    def fake_write(*a, **kw):
        writes["n"] += 1
        # First draft comes back; every rewrite fails like an all-providers outage.
        return json.loads(json.dumps(script)) if writes["n"] == 1 else {"beats": []}

    def fake_render(cfg, scr, work_dir, *, telemetry_path=None):
        mp4 = Path(work_dir) / "final_short.mp4"
        mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 2048)
        if telemetry_path is not None:
            Path(telemetry_path).write_text("{}", encoding="utf-8")
        return mp4

    with (
        patch("engine.orchestrator.ingest_youtube_analytics"),
        patch("engine.orchestrator.run_analyst", return_value={}),
        patch("engine.orchestrator.next_experiment", return_value=None),
        patch(
            "engine.orchestrator.pick_topic",
            return_value={"id": "hold-test", "bucket": "Behavioral Money Math", "topic_pillar": "fee_drag",
                          "opening_scene": "grocery_aisle"},
        ),
        patch("engine.orchestrator.write_script", side_effect=fake_write),
        patch("engine.orchestrator.critique_script", return_value=(False, critic_reason)),
        patch("engine.orchestrator.direct", side_effect=lambda cfg, m, beats, fmt, **kw: beats),
        patch("engine.orchestrator.render_short", side_effect=fake_render),
        patch("engine.orchestrator.evaluate_director_gate",
              side_effect=lambda cfg, scr, **kw: GateResult(passed=True, failing_stage="", reasons=[])),
        patch("engine.orchestrator.probe_video_stream", return_value={
            "width": 1080, "height": 1920, "fps": 60.0, "duration_sec": 45.0,
            "video_duration_sec": 45.0, "audio_duration_sec": 45.0,
        }),
        patch("engine.orchestrator._analyze_audio_pauses", return_value={"ok": True, "median_rms": 0.12}),
    ):
        return generate_short_bundle(theme_cfg, models_cfg, tmp_path / "bundle", max_qa_retries=3,
                                     persist_learning=False)


def test_rejected_script_with_writers_down_is_held(tmp_path: Path):
    with pytest.raises(ShortHeldForReview) as exc:
        _run_bundle(tmp_path, BLOCKING_NOTES[0])
    assert "arithmetic" in str(exc.value)
    assert not (tmp_path / "bundle" / "video.mp4").exists()


def test_style_note_with_writers_down_still_ships(tmp_path: Path):
    _run_bundle(tmp_path, STYLE_NOTES[1])
    assert (tmp_path / "bundle" / "video.mp4").exists()


def test_wrong_math_in_margin_rule_blocks_shipping():
    from engine.agents.review_hold import is_blocking_review_rejection
    # Dec 18: this review was on the $48 Short that shipped anyway.
    assert is_blocking_review_rejection(
        'The closing rule is broken: "Margin Rule: multiply each payment by twelve" is mathematically wrong for the weekly case.'
    )
    assert is_blocking_review_rejection('The script misstates the comparison as compounding.')
    assert not is_blocking_review_rejection('The hook could be punchier and the rhythm feels choppy.')


def test_frame_check_flags_a_card_past_the_frame_edge():
    from PIL import Image
    from engine.renderer import compositor as c

    c.reset_frame_audit()
    frame = Image.new('RGBA', (1080, 1920), (250, 248, 240, 255))
    card = Image.new('RGBA', (300, 200), (255, 255, 255, 255))
    c._composite_rgba_onto(frame, card, (100, 400))
    assert c.frame_audit_issues() == []
    c._composite_rgba_onto(frame, card, (900, 400))
    issues = c.frame_audit_issues()
    assert issues and 'past the frame edge' in issues[0]
    c.reset_frame_audit()
