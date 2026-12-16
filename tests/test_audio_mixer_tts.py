import asyncio
import sys
from array import array
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import edge_tts.exceptions

from engine.renderer.audio_mixer import _synth_tts, reset_edge_tts_circuit_breaker
from engine.weekly_episode import _atempo_scale_clips, _cap_narration_words


def test_synth_tts_recovers_after_connection_closed_before_audio(tmp_path: Path):
    reset_edge_tts_circuit_breaker()
    out_mp3 = tmp_path / "beat.mp3"
    err_cls = getattr(
        edge_tts.exceptions,
        "ConnectionClosedBeforeAudio",
        edge_tts.exceptions.NoAudioReceived,
    )

    attempts = {"count": 0}
    seen_voices = []

    class FakeCommunicate:
        def __init__(self, text, voice, rate, pitch, boundary):
            seen_voices.append(voice)

        async def stream(self):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise err_cls("close code 1006")
            yield {"type": "audio", "data": b"\xff\xfb\x90\x00" * 400}
            yield {
                "type": "WordBoundary",
                "offset": 1_000_000,
                "duration": 2_000_000,
                "text": "Hello",
            }

    with (
        patch("engine.renderer.audio_mixer.edge_tts.Communicate", FakeCommunicate),
        patch("engine.renderer.audio_mixer.asyncio.sleep", new=AsyncMock()),
    ):
        boundaries = asyncio.run(
            _synth_tts(
                text="Hello",
                voice="en-US-AndrewMultilingualNeural",
                rate="+0%",
                pitch="+0Hz",
                out_mp3=out_mp3,
            )
        )

    assert attempts["count"] == 2
    assert len(seen_voices) == 2
    assert len(set(seen_voices)) == 2
    assert out_mp3.exists()
    assert out_mp3.stat().st_size > 1024
    assert len(boundaries) == 1
    assert boundaries[0]["word"] == "Hello"


def test_synth_tts_circuit_breaker_switches_to_gtts_after_two_consecutive_failures(tmp_path: Path):
    reset_edge_tts_circuit_breaker()
    err_cls = getattr(
        edge_tts.exceptions,
        "ConnectionClosedBeforeAudio",
        edge_tts.exceptions.NoAudioReceived,
    )

    edge_calls = {"count": 0}

    class AlwaysFailCommunicate:
        def __init__(self, text, voice, rate, pitch, boundary):
            edge_calls["count"] += 1

        async def stream(self):
            if False:
                yield {}
            raise err_cls("blocked")

    gtts_calls = {"count": 0}

    def fake_gtts_atempo(text: str, out_mp3: Path, atempo: float = 1.12):
        gtts_calls["count"] += 1
        assert atempo == 1.12
        out_mp3.write_bytes(b"\xff\xfb\x90\x00" * 400)

    with (
        patch("engine.renderer.audio_mixer.edge_tts.Communicate", AlwaysFailCommunicate),
        patch("engine.renderer.audio_mixer.asyncio.sleep", new=AsyncMock()),
        patch("engine.renderer.audio_mixer._synth_gtts_with_atempo", side_effect=fake_gtts_atempo),
    ):
        # Beat 1 & Beat 2: each tries edge-tts 2 times (4 total), then falls back to gTTS
        asyncio.run(_synth_tts("Beat 1", "en-US-AndrewMultilingualNeural", "+0%", "+0Hz", tmp_path / "b1.mp3"))
        asyncio.run(_synth_tts("Beat 2", "en-US-AndrewMultilingualNeural", "+0%", "+0Hz", tmp_path / "b2.mp3"))
        assert edge_calls["count"] == 4
        assert gtts_calls["count"] == 2

        # Beat 3: circuit breaker is open, so edge-tts is bypassed completely (still 4)
        asyncio.run(_synth_tts("Beat 3", "en-US-AndrewMultilingualNeural", "+0%", "+0Hz", tmp_path / "b3.mp3"))
        assert edge_calls["count"] == 4
        assert gtts_calls["count"] == 3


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
