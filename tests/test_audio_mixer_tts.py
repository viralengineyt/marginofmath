import asyncio
import sys
from array import array
from pathlib import Path
import subprocess
from unittest.mock import AsyncMock, patch
import wave

from engine.renderer.audio_mixer import _synth_tts, reset_edge_tts_circuit_breaker
from engine.weekly_episode import _atempo_scale_clips, _cap_narration_words


def test_synth_tts_uses_local_piper_without_cloud_calls(tmp_path: Path):
    reset_edge_tts_circuit_breaker()
    out_wav = tmp_path / "beat.wav"

    def fake_piper(text: str, dst: Path, *, rate: str = "+0%", timeout_sec: float = 15.0):
        assert timeout_sec == 15.0
        with wave.open(str(dst), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(22050)
            wf.writeframes(b"\x01\x00" * 4000)

    with patch("engine.renderer.audio_mixer._synth_piper_wav", side_effect=fake_piper) as mock_piper:
        boundaries = asyncio.run(
            _synth_tts(
                text="Hello offline world.",
                voice="en_US-lessac-medium",
                rate="+0%",
                pitch="+0Hz",
                out_path=out_wav,
            )
        )

    assert mock_piper.call_count == 1
    assert boundaries == []
    assert out_wav.exists() and out_wav.stat().st_size > 1024
    with wave.open(str(out_wav), "rb") as wf:
        assert wf.getframerate() == 48000
        assert wf.getnchannels() == 2
        assert wf.getsampwidth() == 2


def test_synth_tts_falls_back_to_espeak_ng_when_piper_unavailable(tmp_path: Path):
    reset_edge_tts_circuit_breaker()
    out_wav = tmp_path / "fallback.wav"
    seen_cmds: list[list[str]] = []

    orig_run = subprocess.run

    def fake_subproc(cmd, **kwargs):
        seen_cmds.append(list(cmd))
        if cmd[0] == "espeak-ng":
            with wave.open(str(cmd[cmd.index("-w") + 1]), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(22050)
                wf.writeframes(b"\x02\x00" * 4000)
            return type("CP", (), {"returncode": 0})()
        return orig_run(cmd, **kwargs)

    with (
        patch("engine.renderer.audio_mixer._synth_piper_wav", side_effect=TimeoutError("Piper download timed out")),
        patch("engine.renderer.audio_mixer.subprocess.run", side_effect=fake_subproc),
    ):
        asyncio.run(_synth_tts("Beat 1", "en_US-lessac-medium", "+0%", "+0Hz", out_wav))

    assert any(cmd[0] == "espeak-ng" for cmd in seen_cmds)
    assert out_wav.exists() and out_wav.stat().st_size > 1024


def test_auto_adjust_narration_tempo_scales_626s_into_480_540s(tmp_path: Path):
    # 626.0s at 24000 Hz across 2 clips
    total_samples = int(626.0 * 24000)
    half = total_samples // 2
    clips = [array("h", [0] * half), array("h", [0] * half)]
    timings = [[{"word": "start", "start": 0.0, "end": 1.0}], [{"word": "end", "start": 0.0, "end": 2.0}]]

    ratio = max(0.85, min(1.35, 626.0 / 515.0))

    def fake_check_output(cmd):
        in_idx = cmd.index("-i") + 1
        in_wav = Path(cmd[in_idx])
        assert in_wav.exists()
        # Return scaled PCM length (~ half / ratio)
        scaled_len = int(half / ratio)
        return array("h", [0] * scaled_len).tobytes()

    with patch("engine.weekly_episode.subprocess.check_output", side_effect=fake_check_output):
        scaled_clips, scaled_timings = _atempo_scale_clips(
            clips=clips,
            timings=timings,
            ratio=ratio,
            ff="ffmpeg",
            work=tmp_path,
            samples_per_frame=400,
        )

    new_seconds = sum(map(len, scaled_clips)) / 24000
    assert 480.0 <= new_seconds <= 540.0
    assert scaled_timings[0][0]["end"] < 1.0


def test_cap_narration_words_caps_at_1250():
    shots = [
        {"spoken_text": " ".join(["word"] * 700)},
        {"spoken_text": " ".join(["word"] * 700)},
    ]
    _cap_narration_words(shots, max_words=1250)
    total = sum(len(s["spoken_text"].split()) for s in shots)
    assert total == 1250


def test_ensure_thumbnail_under_limit_compresses_oversized_png(tmp_path: Path):
    import os
    from PIL import Image
    from engine.renderer.thumbnail import ensure_thumbnail_under_limit

    big_png = tmp_path / "thumb.png"
    # Random noise PNG to exceed 1.9 MB
    raw = os.urandom(1280 * 720 * 3)
    img = Image.frombytes("RGB", (1280, 720), raw)
    img.save(big_png, format="PNG")
    assert big_png.stat().st_size > 1_900_000

    compressed = ensure_thumbnail_under_limit(big_png, max_bytes=1_900_000)
    assert compressed.exists()
    assert compressed.stat().st_size <= 1_900_000


def test_vision_qa_gracefully_skips_on_api_429(tmp_path: Path, monkeypatch):
    from engine.agents.video_qa_gate import run_gemini_vision_rule_learner

    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    filmstrip = tmp_path / "qa_filmstrip.png"
    filmstrip.write_bytes(b"png")

    with patch("engine.agents.video_qa_gate.generate_vision_json", side_effect=RuntimeError("429 Resource Exhausted")):
        updated, rules = run_gemini_vision_rule_learner(filmstrip, content_mode="longform", sample=False)

    assert updated is False
    assert rules == []


def test_extract_json_object_handles_fences_and_trailing_commas():
    from engine.weekly_episode import _extract_json_object

    raw = """Here is the script:
```json
{
  "title": "Test Episode",
  "scenes": [
    {"heading": "Hook",},
  ],
}
```
"""
    parsed = _extract_json_object(raw)
    assert parsed["title"] == "Test Episode"
    assert parsed["scenes"][0]["heading"] == "Hook"


def test_synth_sentence_paced_audio_allows_gtts_empty_word_timings(tmp_path: Path):
    import wave
    from engine.renderer.audio_mixer import synth_sentence_paced_audio

    out_wav = tmp_path / "paced.wav"

    def fake_run_ffmpeg(*args):
        target = Path(args[-1])
        with wave.open(str(target), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(24000)
            wf.writeframes(b"\x00\x00" * 2400)

    with (
        patch("engine.renderer.audio_mixer._synth_tts", new=AsyncMock(return_value=[])),
        patch("engine.renderer.audio_mixer._run_ffmpeg", side_effect=fake_run_ffmpeg),
    ):
        marks, trim = synth_sentence_paced_audio(
            "First sentence. Second sentence.",
            out_wav,
            voice="en-US-AndrewMultilingualNeural",
            rate="+0%",
            pitch="+0Hz",
            work_dir=tmp_path,
            prefix="test_gtts",
            sample_rate="24000",
        )

    assert marks == []
    assert trim == 0.0
    assert out_wav.exists()
    assert out_wav.stat().st_size > 44


def test_normalize_tts_text_natural_currency_and_percent():
    from engine.renderer.audio_mixer import normalize_tts_text

    assert normalize_tts_text("$12,000") == "twelve thousand dollars"
    assert normalize_tts_text("$2.50") == "two dollars fifty"
    assert normalize_tts_text("25%") == "twenty-five percent"


def test_locked_camera_scale_and_calm_head_posture():
    from PIL import Image
    from engine.renderer.compositor import _apply_camera_motion
    from engine.renderer.finley_rig import POSE_PARAMS, get_finley_joint_state

    img = Image.new("RGB", (64, 64), (244, 241, 234))
    for motion in ("steady", "zoom_in", "zoom_out", "punch_in", "pan_right"):
        out = _apply_camera_motion(img, motion, 0.5, 64, 64)
        assert out is img

    for pose_name in POSE_PARAMS:
        st = get_finley_joint_state(pose_name, pose_name, 1.0, True, 12, fps=60.0, pose_elapsed=0.3, speech_energy=0.9)
        assert abs(st["head_tilt_deg"]) <= 1.5, f"{pose_name} head_tilt_deg={st['head_tilt_deg']} exceeded 1.5"


def test_edge_tts_primary_falls_back_to_piper_on_error(tmp_path: Path):
    reset_edge_tts_circuit_breaker()
    out_wav = tmp_path / "fallback_edge.wav"

    def fake_piper(text: str, dst: Path, *, rate: str = "+0%", timeout_sec: float = 15.0):
        with wave.open(str(dst), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(22050)
            wf.writeframes(b"\x01\x00" * 4000)

    with (
        patch("engine.renderer.audio_mixer._synth_edge_tts", side_effect=TimeoutError("12s timeout")),
        patch("engine.renderer.audio_mixer._synth_piper_wav", side_effect=fake_piper) as mock_piper,
    ):
        asyncio.run(_synth_tts("Check $2.50", "en-US-AndrewNeural", "+2%", "+0Hz", out_wav))

    assert mock_piper.call_count == 1
    assert out_wav.exists() and out_wav.stat().st_size > 1024
    reset_edge_tts_circuit_breaker()
