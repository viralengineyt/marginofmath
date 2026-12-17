"""Smoke tests verifying 100% crash immunity across audio pacing, edge-tts circuit breaker, and Short QA."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys
import types
from unittest.mock import AsyncMock, patch
import wave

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

from engine.agents.critic_agent import critique_script
from engine.agents.director_gate import GateResult
from engine.agents.script_agent import clean_dangling_loop_bridge, repair_short_script
from engine.orchestrator import generate_short_bundle
from engine.pipeline import DEFAULT_SAMPLE_SHORT_SCRIPT
from engine.renderer.audio_mixer import (
    _synth_tts,
    normalize_wav_48k_stereo,
    reset_edge_tts_circuit_breaker,
)
from engine.weekly_episode import render as render_longform


def _write_silence_wav(path: Path, seconds: float, sr: int = 24000, channels: int = 1) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    n_samples = max(1, int(round(seconds * sr))) * channels
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(b"\x00\x00" * n_samples)


def test_longform_render_auto_scales_626s_without_pacing_error(tmp_path: Path):
    theme_cfg = yaml.safe_load(Path("config/themes/money_psychology/theme.yaml").read_text(encoding="utf-8"))
    models_cfg = yaml.safe_load(Path("config/models.yaml").read_text(encoding="utf-8"))

    episode = {
        "title": "Why Paying $14 to Dodge a $6 Fee Costs You $8",
        "thumbnail_text": "$6 vs $14",
        "description": "Comparing two checkout receipts over a year.",
        "tags": ["checkout math", "hidden fees", "money math"],
        "scenes": [
            {
                "stage": "setup_and_trap",
                "heading": "Cart Trap",
                "evidence": "$36 vs $44",
                "spoken_text": "You spend forty four dollars to dodge a six dollar delivery fee.",
            },
            {
                "stage": "math_simulation",
                "heading": "Annual Leak",
                "evidence": "$320/yr lost",
                "spoken_text": "Forty trips times eight dollars equals three hundred twenty dollars lost.",
            },
            {
                "stage": "edge_cases_and_rule",
                "heading": "Wait Rule",
                "evidence": "Check total",
                "spoken_text": "Compare the full final receipt before adding filler items.",
            },
        ],
    }

    # Each of the 3 scenes returns ~208.67s -> 626.0s total (outside 480-540s).
    def fake_synth_paced(text, out_wav, **kwargs):
        _write_silence_wav(Path(out_wav), 208.6667, sr=24000, channels=1)
        return [{"word": "math", "start": 0.1, "end": 0.4}], 0.0

    compiled_clips = []

    def fake_compile_kf(kfs, dur, out_clip, **kwargs):
        if Path(out_clip).name != "outro_slate.mp4":
            assert len(kfs) >= 2
        compiled_clips.append((len(kfs), dur))
        Path(out_clip).write_bytes(b"MP4" * 100)
        return Path(out_clip)

    def fake_concat_mux(clips_in, audio_in, out_file, **kwargs):
        Path(out_file).write_bytes(b"MP4" * 400)
        return Path(out_file)

    def fake_check_output(cmd):
        if "-filter:a" in cmd:
            filt = cmd[cmd.index("-filter:a") + 1]
            ratio_str = filt.split("atempo=")[-1].split(",")[0]
            ratio = float(ratio_str)
            in_wav = Path(cmd[cmd.index("-i") + 1])
            with wave.open(str(in_wav), "rb") as wf:
                n = wf.getnframes()
            scaled_n = int(round(n / ratio))
            return b"\x00\x00" * scaled_n
        in_wav = Path(cmd[cmd.index("-i") + 1])
        with wave.open(str(in_wav), "rb") as wf:
            return wf.readframes(wf.getnframes())

    def fake_mix(concat, out_aac, sr, cues, duration, *a, **kw):
        Path(out_aac).write_bytes(b"AAC")

    out_mp4 = tmp_path / "out.mp4"
    tele_json = tmp_path / "telemetry.json"
    work_dir = tmp_path / "work"
    work_dir.mkdir(parents=True, exist_ok=True)

    from PIL import Image

    tiny_rgb = Image.new("RGB", (1920, 1080), (250, 249, 245))
    tiny_rgba = Image.new("RGBA", (320, 520), (0, 0, 0, 0))

    with (
        patch("engine.weekly_episode.ffmpeg_bin", return_value="ffmpeg"),
        patch("engine.weekly_episode.synth_sentence_paced_audio", side_effect=fake_synth_paced),
        patch("engine.weekly_episode.subprocess.check_output", side_effect=fake_check_output),
        patch("engine.weekly_episode.normalize_wav_48k_stereo", side_effect=lambda src, dst, **kw: dst.write_bytes(b"RIFF" * 400) or dst),
        patch("engine.weekly_episode.mix_soundtrack", side_effect=fake_mix),
        patch("engine.weekly_episode.compile_keyframe_scene_clip", side_effect=fake_compile_kf),
        patch("engine.weekly_episode.concat_scene_clips_with_audio", side_effect=fake_concat_mux),
        patch("engine.weekly_episode.subprocess.run"),
        patch("engine.weekly_episode._draw_landscape_story_backdrop", return_value=tiny_rgb),
        patch("engine.weekly_episode.render_finley_rig", return_value=tiny_rgba),
        patch("engine.weekly_episode.render_top_act_progress_bar"),
        patch("engine.weekly_episode._draw_dynamic_stage"),
        patch("engine.weekly_episode._draw_landscape_caption"),
    ):
        render_longform(
            episode,
            theme_cfg,
            models_cfg,
            work_dir,
            out_mp4,
            False,
            duration_range=(480, 540),
            target_mid_sec=508,
            offline_director=True,
            telemetry_path=tele_json,
            fps=60,
        )

    tele = json.loads(tele_json.read_text(encoding="utf-8"))
    # 626.8s of narration may only be sped up by LONGFORM_ATEMPO_MAX (1.10x), so the
    # episode runs ~570s of speech plus the 12s outro instead of being squeezed to 508s.
    assert 575.0 <= tele["duration_sec"] <= 590.0
    assert len(compiled_clips) == 4
    assert compiled_clips[-1][1] == 12.0
    assert out_mp4.exists()


def test_edge_tts_circuit_breaker_and_48khz_stereo_normalization(tmp_path: Path):
    reset_edge_tts_circuit_breaker()

    def fake_espeak(text: str, out_wav: Path, *, timeout_sec: float = 10.0):
        _write_silence_wav(out_wav, 1.0, sr=22050, channels=1)

    with (
        patch("engine.renderer.audio_mixer._synth_piper_wav", side_effect=RuntimeError("no piper model")),
        patch("engine.renderer.audio_mixer._synth_espeak_wav", side_effect=fake_espeak),
    ):
        b3 = tmp_path / "b3.wav"
        asyncio.run(_synth_tts("Beat 3", "en_US-lessac-medium", "+0%", "+0Hz", b3))

    norm_wav = tmp_path / "b3_48k.wav"
    normalize_wav_48k_stereo(b3, norm_wav, min_bytes=1024)
    assert norm_wav.stat().st_size > 1024
    with wave.open(str(norm_wav), "rb") as wf:
        assert wf.getframerate() == 48000
        assert wf.getnchannels() == 2
        assert wf.getsampwidth() == 2


def test_orchestrator_repairs_dangling_because_and_ships_rounding_nitpick_candidate(tmp_path: Path):
    theme_cfg = yaml.safe_load(Path("config/themes/money_psychology/theme.yaml").read_text(encoding="utf-8"))
    models_cfg = yaml.safe_load(Path("config/models.yaml").read_text(encoding="utf-8"))

    # Craft a script ending with a dangling "because" + a minor bank/AI cliché that must be repaired pre-render.
    dangling_script = json.loads(json.dumps(DEFAULT_SAMPLE_SHORT_SCRIPT))
    dangling_script["beats"][-1]["spoken_text"] = (
        "Furthermore, unless the big bag genuinely beats the smaller unit price, grabbing bulk from Chase Bank "
        "just adds fifty cents per hundred grams to your Tuesday morning mug because"
    )

    assert clean_dangling_loop_bridge("Paying $44 costs more because").endswith("more.")
    repaired = repair_short_script(dangling_script, theme_cfg)
    assert not repaired["beats"][-1]["spoken_text"].lower().endswith("because")
    assert "chase bank" not in repaired["beats"][-1]["spoken_text"].lower()
    assert "furthermore" not in repaired["beats"][-1]["spoken_text"].lower()

    # Verify critic_agent tolerates $1,025.38 vs $1,025.35 rounding nitpick
    with patch(
        "engine.agents.critic_agent.generate_json",
        return_value={"approved": False, "reason": "Compound total shows $1,025.38 vs $1,025.35 expected."},
    ):
        ok, msg = critique_script(theme_cfg, models_cfg, repaired, story_mode=True)
    assert ok is True, msg
    assert "rounding tolerance" in msg.lower()

    # Verify orchestrator ships repaired best candidate when critic rejects (soft nitpick) and gate has soft warning,
    # while deterministic technical checks pass.
    def fake_render_short(cfg, scr, work_dir, *, telemetry_path=None):
        assert not scr["beats"][-1]["spoken_text"].lower().endswith("because")
        mp4 = Path(work_dir) / "final_short.mp4"
        mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 2048)
        if telemetry_path is not None:
            Path(telemetry_path).write_text("{}", encoding="utf-8")
        return mp4

    render_calls = {"n": 0}

    def counted_render(cfg, scr, work_dir, *, telemetry_path=None):
        render_calls["n"] += 1
        return fake_render_short(cfg, scr, work_dir, telemetry_path=telemetry_path)

    with (
        patch("engine.orchestrator.ingest_youtube_analytics"),
        patch("engine.orchestrator.run_analyst", return_value={}),
        patch("engine.orchestrator.next_experiment", return_value=None),
        patch(
            "engine.orchestrator.pick_topic",
            return_value={
                "id": "unit-price-smoke",
                "bucket": "Unit Price & Shrinkflation",
                "topic_pillar": "unit_price_math",
                "opening_scene": "grocery_aisle",
            },
        ),
        patch("engine.orchestrator.write_script", return_value=json.loads(json.dumps(dangling_script))),
        patch("engine.orchestrator.critique_script", return_value=(False, "Soft style nitpick")),
        patch("engine.orchestrator.direct", side_effect=lambda cfg, m, beats, fmt, **kw: beats),
        patch("engine.orchestrator.render_short", side_effect=counted_render),
        patch(
            "engine.orchestrator.evaluate_director_gate",
            side_effect=lambda cfg, scr, **kw: GateResult(passed=(not kw.get("check_media")), failing_stage="renderer", reasons=(["soft polish note"] if kw.get("check_media") else [])),
        ),
        patch(
            "engine.orchestrator.probe_video_stream",
            return_value={
                "width": 1080,
                "height": 1920,
                "fps": 60.0,
                "duration_sec": 49.5,
                "video_duration_sec": 49.5,
                "audio_duration_sec": 49.5,
            },
        ),
        patch("engine.orchestrator._analyze_audio_pauses", return_value={"ok": True, "median_rms": 0.12}),
    ):
        meta = generate_short_bundle(
            theme_cfg,
            models_cfg,
            tmp_path / "bundle",
            max_qa_retries=3,
            persist_learning=False,
        )

    assert render_calls["n"] <= 2
    assert (tmp_path / "bundle" / "video.mp4").exists()
    assert not meta["script"]["beats"][-1]["spoken_text"].lower().endswith("because")


def test_finalize_cli_parsing_never_raises_attribute_error(tmp_path: Path, monkeypatch):
    import sys
    import engine.pipeline as pipeline_mod

    bundle_dir = tmp_path / "bundle"
    results_dir = tmp_path / "results"
    bundle_dir.mkdir(parents=True, exist_ok=True)
    results_dir.mkdir(parents=True, exist_ok=True)
    (bundle_dir / "metadata.json").write_text(
        json.dumps({"version": 1, "content_mode": "short", "sample": True, "video_file": "video.mp4"}),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        sys,
        "argv",
        ["engine.pipeline", "finalize", "--bundle-dir", str(bundle_dir), "--results-dir", str(results_dir)],
    )
    pipeline_mod.main()


def test_currency_and_percent_tts_normalization():
    from engine.renderer.audio_mixer import normalize_tts_text

    out = normalize_tts_text("Paying $12,000 at 3% vs $1,025.38 or $6/mo costs 15.5%.")
    assert "twelve thousand dollars" in out
    assert "three percent" in out
    assert "one thousand twenty five dollars thirty-eight" in out
    assert "six dollars per month" in out
    assert "fifteen point five percent" in out
    assert "$" not in out
    assert "%" not in out


def test_single_source_chart_math_consistency():
    from engine.weekly_episode import _scene_to_chart_spec, align_spoken_vs_chart_metrics, derive_scene_math_model

    scenes = [
        {
            "heading": "Interest Share",
            "evidence": "3% interest rate",
            "chart_type": "donut_ring_breakdown",
            "spoken_text": "At 3% interest on $12,000, the math is clear.",
            "chart": {
                "chart_type": "donut_ring_breakdown",
                "center_value": "5%",
                "slices": [
                    {"label": "Interest", "value": 5},
                    {"label": "Principal", "value": 95},
                ],
            },
        }
    ]
    model = derive_scene_math_model(scenes[0]["spoken_text"], scenes[0]["evidence"], scenes[0]["heading"])
    assert model["interest_pct"] == 3
    assert model["principal_pct"] == 97
    aligned = align_spoken_vs_chart_metrics(scenes)
    chart = _scene_to_chart_spec(aligned[0])
    assert chart["center_value"] == "3%"
    assert chart["slices"][0]["value"] == 3
    assert chart["slices"][1]["value"] == 97
    assert chart["slices"][0]["value"] + chart["slices"][1]["value"] == 100


def test_unified_playlist_and_12s_comment_posting():
    from engine.agents.uploader_agent import (
        MASTER_PLAYLIST_TITLE,
        _ensure_master_playlist_and_insert,
        _post_top_level_comment,
    )

    calls = {"playlists_insert": 0, "playlist_items_insert": 0, "comment_insert": 0, "sleeps": []}

    class FakeExec:
        def __init__(self, payload):
            self._p = payload

        def execute(self):
            return self._p

    class FakePlaylists:
        def list(self, **kw):
            return FakeExec({"items": []})

        def insert(self, **kw):
            calls["playlists_insert"] += 1
            assert kw["body"]["snippet"]["title"] == MASTER_PLAYLIST_TITLE
            return FakeExec({"id": "PL_MASTER_123"})

    class FakePlaylistItems:
        def insert(self, **kw):
            calls["playlist_items_insert"] += 1
            assert kw["body"]["snippet"]["playlistId"] == "PL_MASTER_123"
            assert kw["body"]["snippet"]["resourceId"]["videoId"] == "VID_ABC"
            return FakeExec({"id": "PLI_1"})

    class FakeCommentThreads:
        def insert(self, **kw):
            calls["comment_insert"] += 1
            return FakeExec({"id": "CMT_1"})

        def list(self, **kw):
            return FakeExec({"items": [{"id": "CMT_1"}]})

    class FakeYT:
        def playlists(self):
            return FakePlaylists()

        def playlistItems(self):
            return FakePlaylistItems()

        def commentThreads(self):
            return FakeCommentThreads()

    yt = FakeYT()
    pl_id, pl_url, added = _ensure_master_playlist_and_insert(yt, "VID_ABC")
    assert added is True
    assert pl_id == "PL_MASTER_123"
    assert "PL_MASTER_123" in pl_url
    assert calls["playlists_insert"] == 1
    assert calls["playlist_items_insert"] == 1

    cmt_id, posted = _post_top_level_comment(
        yt, "VID_ABC", f"Math check!\n{pl_url}", sleep_fn=lambda s: calls["sleeps"].append(s)
    )
    assert posted is True
    assert cmt_id == "CMT_1"
    assert calls["sleeps"] == [12.0]


def test_thumbnail_copy_clamped_to_three_words():
    from engine.renderer.thumbnail import extract_thumbnail_copy

    ep = {
        "title": "Why Paying $14 to Dodge a $6 Fee Costs You $8",
        "thumbnail_text": "Spending $44 Extra Dollars Every Single Week",
        "scenes": [{"evidence": "$36 vs $44"}],
    }
    copy = extract_thumbnail_copy(ep)
    assert copy["word_count"] <= 3
    assert not copy["repeats_title"]


def test_generate_bundle_bypasses_pre_publish_gate_when_video_exists(tmp_path: Path):
    import engine.pipeline as pipeline_mod
    import engine.weekly_episode as weekly_mod

    bundle_dir = tmp_path / "bundle"
    bundle_dir.mkdir(parents=True, exist_ok=True)
    (bundle_dir / "video.mp4").write_bytes(b"MP4DATA" * 20)

    fake_meta = {
        "content_mode": "longform",
        "video_file": "video.mp4",
        "script": {"title": "Test Title", "description": "Test desc", "scenes": [{"spoken_text": "Statement opening."}]},
        "topic": {"scenario": "Test scenario"},
    }
    fake_qa = types.SimpleNamespace(passed=True, reasons=[], failed_gates=[], metrics={"ok": True}, filmstrip_path="")

    with (
        patch.object(weekly_mod, "generate_longform_bundle", return_value=fake_meta),
        patch.object(pipeline_mod, "run_mp4_qa_gate", return_value=fake_qa),
        patch.object(
            pipeline_mod,
            "validate_pre_publish_gate",
            return_value="Pre-publish deduplication gate blocked repeated opening structure 'statement'.",
        ),
        patch.object(pipeline_mod, "run_gemini_vision_rule_learner", return_value=(None, [])),
    ):
        result = pipeline_mod.generate_bundle(
            content_mode="longform",
            bundle_dir=bundle_dir,
            sample=False,
            persist_learning=False,
            archive_dir=None,
        )

    assert "repeated opening structure" in result["pre_publish_gate_warning"]
    assert (bundle_dir / "metadata.json").exists()
