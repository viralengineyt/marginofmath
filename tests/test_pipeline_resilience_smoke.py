"""Smoke tests verifying 100% crash immunity across audio pacing, edge-tts circuit breaker, and Short QA."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys
import types
from unittest.mock import AsyncMock, patch
import wave

import edge_tts.exceptions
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

    # Mock FFmpeg subprocess calls so we verify render()'s atempo + chapter + frame sync logic without rendering 9m MP4.
    recorded_popen_args = []

    class FakeStdin:
        def __init__(self):
            self.bytes_written = 0

        def write(self, data):
            self.bytes_written += len(data)

        def close(self):
            pass

    class FakePopen:
        def __init__(self, args, **kwargs):
            recorded_popen_args.append(args)
            self.stdin = FakeStdin()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def wait(self):
            return 0

    def fake_check_output(cmd):
        if "-filter:a" in cmd:
            # _atempo_scale_clips: parse ratio and return scaled 24kHz mono PCM
            filt = cmd[cmd.index("-filter:a") + 1]
            ratio_str = filt.split("atempo=")[-1].split(",")[0]
            ratio = float(ratio_str)
            in_wav = Path(cmd[cmd.index("-i") + 1])
            with wave.open(str(in_wav), "rb") as wf:
                n = wf.getnframes()
            scaled_n = int(round(n / ratio))
            return b"\x00\x00" * scaled_n
        # Initial scene read: 208.6667s at 24kHz mono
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
        patch("engine.weekly_episode.subprocess.Popen", side_effect=FakePopen),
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
            target_mid_sec=515,
            offline_director=True,
            telemetry_path=tele_json,
            fps=1,
        )

    tele = json.loads(tele_json.read_text(encoding="utf-8"))
    assert 480.0 <= tele["duration_sec"] <= 540.0
    assert len(tele["frames"]) == round(tele["duration_sec"] * 1)
    assert abs(len(tele["frames"]) / 1.0 - tele["duration_sec"]) <= 0.08


def test_edge_tts_circuit_breaker_and_48khz_stereo_normalization(tmp_path: Path):
    reset_edge_tts_circuit_breaker()
    err_cls = getattr(
        edge_tts.exceptions,
        "ConnectionClosedBeforeAudio",
        edge_tts.exceptions.NoAudioReceived,
    )

    edge_calls = {"count": 0}

    class BrokenCommunicate:
        def __init__(self, *args, **kwargs):
            edge_calls["count"] += 1

        async def stream(self):
            if False:
                yield {}
            raise err_cls("close code 1006")

    def fake_gtts(text: str, out_mp3: Path, atempo: float = 1.12):
        # Write a mono 22.05kHz WAV as simulated gTTS decode input, then verify normalize_wav_48k_stereo converts it.
        _write_silence_wav(out_mp3, 1.0, sr=22050, channels=1)

    with (
        patch("engine.renderer.audio_mixer.edge_tts.Communicate", BrokenCommunicate),
        patch("engine.renderer.audio_mixer.asyncio.sleep", new=AsyncMock()),
        patch("engine.renderer.audio_mixer._synth_gtts_with_atempo", side_effect=fake_gtts),
    ):
        b1 = tmp_path / "b1.mp3"
        b2 = tmp_path / "b2.mp3"
        b3 = tmp_path / "b3.mp3"
        asyncio.run(_synth_tts("Beat 1", "en-US-AndrewNeural", "+0%", "+0Hz", b1))
        asyncio.run(_synth_tts("Beat 2", "en-US-AndrewNeural", "+0%", "+0Hz", b2))
        assert edge_calls["count"] == 4
        # Circuit breaker open: beat 3 skips edge-tts completely
        asyncio.run(_synth_tts("Beat 3", "en-US-AndrewNeural", "+0%", "+0Hz", b3))
        assert edge_calls["count"] == 4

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
