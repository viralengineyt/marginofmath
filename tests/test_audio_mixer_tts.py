import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import edge_tts.exceptions

from engine.renderer.audio_mixer import _synth_tts


def test_synth_tts_recovers_after_connection_closed_before_audio(tmp_path: Path):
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
            if attempts["count"] <= 2:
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

    assert attempts["count"] == 3
    assert len(seen_voices) == 3
    assert len(set(seen_voices)) == 3
    assert out_mp3.exists()
    assert out_mp3.stat().st_size > 1024
    assert len(boundaries) == 1
    assert boundaries[0]["word"] == "Hello"


def test_synth_tts_falls_back_to_gtts_when_all_edge_attempts_fail(tmp_path: Path):
    out_mp3 = tmp_path / "fallback.mp3"
    err_cls = getattr(
        edge_tts.exceptions,
        "ConnectionClosedBeforeAudio",
        edge_tts.exceptions.NoAudioReceived,
    )

    class AlwaysFailCommunicate:
        def __init__(self, text, voice, rate, pitch, boundary):
            pass

        async def stream(self):
            if False:
                yield {}
            raise err_cls("blocked")

    fake_gtts_instance = MagicMock()

    def fake_save(path_str: str):
        Path(path_str).write_bytes(b"\xff\xfb\x90\x00" * 400)

    fake_gtts_instance.save.side_effect = fake_save

    import sys
    from types import SimpleNamespace

    fake_gtts_cls = MagicMock(return_value=fake_gtts_instance)
    fake_gtts_mod = SimpleNamespace(gTTS=fake_gtts_cls)

    with (
        patch("engine.renderer.audio_mixer.edge_tts.Communicate", AlwaysFailCommunicate),
        patch("engine.renderer.audio_mixer.asyncio.sleep", new=AsyncMock()),
        patch.dict(sys.modules, {"gtts": fake_gtts_mod}),
    ):
        boundaries = asyncio.run(
            _synth_tts(
                text="Fallback test",
                voice="en-US-AndrewMultilingualNeural",
                rate="+0%",
                pitch="+0Hz",
                out_mp3=out_mp3,
            )
        )

    fake_gtts_cls.assert_called_once_with(text="Fallback test", lang="en")
    assert out_mp3.exists()
    assert out_mp3.stat().st_size > 1024
    assert boundaries == []
