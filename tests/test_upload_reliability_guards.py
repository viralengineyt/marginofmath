"""Regression guards for the Dec 15-17 2026 Short/long-form upload failures."""

from __future__ import annotations

import concurrent.futures
from pathlib import Path
from unittest.mock import patch

import pytest

from engine import open_llm
from engine.agents.workflow_healer import automatic_recovery_allowed
from engine.renderer import audio_mixer


# --- Open LLM timeout circuit breaker -------------------------------------------------------


def _always_timeout(*_args, **_kwargs):
    raise TimeoutError('The read operation timed out')


def test_hanging_model_is_skipped_after_repeated_timeouts(monkeypatch):
    open_llm.reset_runtime_caches()
    monkeypatch.setenv('NVIDIA_API_KEY', 'fake')
    monkeypatch.setattr(open_llm, 'urlopen', _always_timeout)
    msgs = [{'role': 'user', 'content': 'hi'}]

    for _ in range(open_llm.MODEL_TIMEOUT_LIMIT):
        with pytest.raises(open_llm.OpenLLMError):
            open_llm._call_openai_chat('nvidia', 'm1', msgs, sleep_fn=lambda _s: None)

    assert ('nvidia', 'm1') in open_llm._retired_models
    open_llm.reset_runtime_caches()


def test_hanging_provider_is_skipped_after_timeouts_across_models(monkeypatch):
    open_llm.reset_runtime_caches()
    monkeypatch.setenv('NVIDIA_API_KEY', 'fake')
    monkeypatch.setattr(open_llm, 'urlopen', _always_timeout)
    msgs = [{'role': 'user', 'content': 'hi'}]

    for idx in range(open_llm.PROVIDER_TIMEOUT_LIMIT):
        with pytest.raises(open_llm.OpenLLMError):
            open_llm._call_openai_chat('nvidia', f'model-{idx}', msgs, sleep_fn=lambda _s: None)

    assert 'nvidia' in open_llm._exhausted_providers
    open_llm.reset_runtime_caches()
    assert 'nvidia' not in open_llm._exhausted_providers


# --- Piper TTS timeout handling -----------------------------------------------------------


def test_piper_timeout_scales_with_text_length():
    short = audio_mixer._piper_timeout_for('Hi there.')
    long = audio_mixer._piper_timeout_for('word ' * 200)
    assert short >= 20.0
    assert long > short
    assert audio_mixer._piper_timeout_for('x' * 100_000) == audio_mixer.PIPER_MAX_TIMEOUT_SEC


def test_piper_timeout_retries_before_espeak(tmp_path: Path):
    calls: list[float] = []

    def flaky_piper(text, out_wav, *, rate='+0%', timeout_sec=15.0):
        calls.append(timeout_sec)
        if len(calls) == 1:
            raise concurrent.futures.TimeoutError()
        Path(out_wav).write_bytes(b'RIFF' + b'\0' * 2048)

    with (
        patch.object(audio_mixer, '_synth_piper_wav', side_effect=flaky_piper),
        patch.object(audio_mixer, '_synth_espeak_wav') as espeak,
    ):
        audio_mixer._synth_piper_with_retry('A long-form narration line.', tmp_path / 'raw.wav')

    assert len(calls) == 2
    assert calls[1] > calls[0]
    espeak.assert_not_called()


def test_espeak_only_after_piper_fails_twice(tmp_path: Path):
    with (
        patch.object(audio_mixer, '_synth_piper_wav', side_effect=concurrent.futures.TimeoutError()) as piper,
        patch.object(audio_mixer, '_synth_espeak_wav') as espeak,
    ):
        audio_mixer._synth_piper_with_retry('Narration.', tmp_path / 'raw.wav')

    assert piper.call_count == 2
    espeak.assert_called_once()


# --- Workflow Healer scope ----------------------------------------------------------------


@pytest.mark.parametrize(
    ('event', 'branch', 'allowed'),
    [
        ('schedule', 'main', True),
        ('workflow_dispatch', 'main', False),  # manual/preview runs and healer retries
        ('schedule', 'claude/some-branch', False),
        ('workflow_dispatch', 'claude/some-branch', False),
    ],
)
def test_automatic_recovery_only_for_scheduled_main_runs(event, branch, allowed):
    ok, reason = automatic_recovery_allowed(event=event, head_branch=branch)
    assert ok is allowed
    assert bool(reason) is (not allowed)
