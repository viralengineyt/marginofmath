import asyncio
from array import array
import concurrent.futures
import json
import math
import os
import subprocess
import threading
import time
import urllib.request
import uuid
import wave
from pathlib import Path
import re

from engine.renderer.design_tokens import ffmpeg_bin, probe_media


class PacingError(ValueError):
    """Rendered speech needs a shorter or longer script."""


class ShortRuntime(PacingError):
    def __init__(self, message, rate_factor):
        super().__init__(message)
        self.rate_factor = rate_factor



SHORT_ATEMPO_MIN = 0.94
SHORT_ATEMPO_MAX = 1.10

def _read_pcm_mono_samples(media_path: Path, sample_rate: int = 16000) -> tuple[array, int]:
    """Load mono 16-bit PCM samples from WAV directly or from MP4/M4A/MP3 via FFmpeg."""
    if media_path.suffix.lower() == '.wav':
        with wave.open(str(media_path), 'rb') as wf:
            ch = max(1, wf.getnchannels())
            sr = max(1, wf.getframerate())
            raw = array('h', wf.readframes(wf.getnframes()))
        if ch == 1:
            return raw, sr
        mono = array('h', (
            max(-32768, min(32767, sum(raw[i:i + ch]) // ch))
            for i in range(0, len(raw) - ch + 1, ch)
        ))
        return mono, sr

    proc = subprocess.run(
        [
            ffmpeg_bin(), '-hide_banner', '-loglevel', 'error',
            '-i', str(media_path),
            '-vn', '-ac', '1', '-ar', str(sample_rate), '-f', 's16le', 'pipe:1',
        ],
        capture_output=True, check=False,
    )
    if proc.returncode != 0 or not proc.stdout:
        return array('h'), sample_rate
    usable = len(proc.stdout) - (len(proc.stdout) % 2)
    samples = array('h')
    samples.frombytes(proc.stdout[:usable])
    return samples, sample_rate


def measure_trailing_silence_sec(media_path: Path, *, threshold_db: float = -38.0) -> float:
    """Measure trailing low-energy silence (seconds) at the end of a WAV, M4A, or MP4 audio track."""
    if not media_path.exists():
        return 0.0
    samples, sr = _read_pcm_mono_samples(media_path)
    if not samples or sr <= 0:
        return 0.0
    win = max(1, sr // 100)  # 10 ms windows
    amp_thresh = 32768.0 * (10.0 ** (float(threshold_db) / 20.0))
    last_active_idx = -1
    for start in range(0, len(samples), win):
        seg = samples[start:start + win]
        if not seg:
            continue
        rms = math.sqrt(sum(x * x for x in seg) / len(seg))
        if rms >= amp_thresh:
            last_active_idx = min(len(samples), start + len(seg))
    if last_active_idx < 0:
        return round(len(samples) / sr, 4)
    trailing_samples = max(0, len(samples) - last_active_idx)
    return round(trailing_samples / sr, 4)


def _ffprobe_duration(media_path: Path) -> float:
    return float(probe_media(media_path)['format']['duration'])


PIPER_MODEL_NAME = 'en_US-ryan-high.onnx'
PIPER_CONFIG_NAME = 'en_US-ryan-high.onnx.json'
PIPER_BASE_URL = 'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ryan/high/'
_PIPER_VOICES = (
    (
        'en_US-ryan-high.onnx',
        'en_US-ryan-high.onnx.json',
        'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ryan/high/',
    ),
    (
        'en_US-lessac-medium.onnx',
        'en_US-lessac-medium.onnx.json',
        'https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/',
    ),
)
_PIPER_VOICE_CACHE: dict[str, object] = {}
_PIPER_LOCK = threading.Lock()
_EDGE_TTS_CIRCUIT_OPEN = False


def reset_edge_tts_circuit_breaker() -> None:
    """Reset the edge-tts circuit breaker so en-US-AndrewNeural is attempted again."""
    global _EDGE_TTS_CIRCUIT_OPEN
    _EDGE_TTS_CIRCUIT_OPEN = False


def _piper_cache_dir() -> Path:
    return Path.home() / '.cache' / 'piper'


def _ensure_piper_voice_files(cache_dir: Path | None = None, *, timeout_sec: float = 15.0) -> tuple[Path, Path]:
    """Download and cache Piper ONNX + JSON voice model (en_US-ryan-high preferred, lessac-medium fallback)."""
    root = cache_dir or _piper_cache_dir()
    root.mkdir(parents=True, exist_ok=True)
    last_exc: Exception | None = None
    for model_name, cfg_name, base_url in _PIPER_VOICES:
        onnx_path = root / model_name
        json_path = root / cfg_name
        try:
            for fname, dst, min_sz in (
                (model_name, onnx_path, 1_000_000),
                (cfg_name, json_path, 100),
            ):
                if dst.exists() and dst.stat().st_size >= min_sz:
                    continue
                url = f'{base_url}{fname}'
                tmp_dst = dst.with_suffix(dst.suffix + '.part')
                req = urllib.request.Request(url, headers={'User-Agent': 'marginofmath-piper-tts'})
                with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                    data = resp.read()
                if len(data) < min_sz:
                    raise RuntimeError(f'Downloaded Piper file {fname} unexpectedly small ({len(data)} bytes).')
                tmp_dst.write_bytes(data)
                tmp_dst.replace(dst)
            return onnx_path, json_path
        except Exception as exc:
            last_exc = exc
            continue
    raise RuntimeError(f'All Piper voice downloads failed: {last_exc}')


def _load_piper_voice(onnx_path: Path, json_path: Path):
    """Load and cache the PiperVoice ONNX model in memory."""
    key = str(onnx_path)
    with _PIPER_LOCK:
        cached = _PIPER_VOICE_CACHE.get(key)
        if cached is not None:
            return cached
        try:
            from piper_tts import PiperVoice  # type: ignore
        except ImportError:
            from piper.voice import PiperVoice  # type: ignore
        voice = PiperVoice.load(str(onnx_path), config_path=str(json_path))
        _PIPER_VOICE_CACHE[key] = voice
        return voice


def _rate_to_length_scale(rate: str) -> float:
    m = re.match(r'^([+\-]?)(\d+)%$', str(rate or '+0%').strip())
    pct = int(m.group(2)) * (-1 if m and m.group(1) == '-' else 1) if m else 0
    mult = max(0.75, min(1.35, 1.0 + pct / 100.0))
    return round(1.0 / mult, 4)


PIPER_MIN_TIMEOUT_SEC = 20.0
PIPER_MAX_TIMEOUT_SEC = 120.0


def _piper_timeout_for(text: str) -> float:
    """Scale Piper's timeout with narration length.

    A flat 15s limit failed on long-form scenes synthesized in parallel (CPU contention) and
    silently swapped the voice to robotic espeak-ng mid-episode (run 50098152543, Dec 17 2026).
    """
    return max(PIPER_MIN_TIMEOUT_SEC, min(PIPER_MAX_TIMEOUT_SEC, PIPER_MIN_TIMEOUT_SEC + 0.1 * len(text or '')))


def _synth_piper_with_retry(spoken: str, raw_wav: Path, *, rate: str = '+0%') -> None:
    """Piper with one longer retry on timeout, then espeak-ng only as a last resort."""
    timeout = _piper_timeout_for(spoken)
    try:
        _synth_piper_wav(spoken, raw_wav, rate=rate, timeout_sec=timeout)
        return
    except concurrent.futures.TimeoutError as exc:
        print(f'[TTS] Piper timed out after {timeout:.0f}s ({type(exc).__name__}); retrying once.', flush=True)
        try:
            _synth_piper_wav(spoken, raw_wav, rate=rate, timeout_sec=min(PIPER_MAX_TIMEOUT_SEC * 1.5, timeout * 2.0))
            return
        except Exception as retry_exc:
            print(f'[TTS] Piper unavailable ({type(retry_exc).__name__}: {retry_exc}); falling back to espeak-ng.', flush=True)
    except Exception as exc:
        print(f'[TTS] Piper unavailable ({type(exc).__name__}: {exc}); falling back to espeak-ng.', flush=True)
    _synth_espeak_wav(spoken, raw_wav, timeout_sec=max(10.0, len(spoken or '') * 0.02))


def _synth_piper_wav(text: str, out_wav: Path, *, rate: str = '+0%', timeout_sec: float = 15.0) -> None:
    """Synthesize speech locally using Piper neural TTS under a timeout.

    Piper writes to a private temp file that only replaces ``out_wav`` on success, so a timed-out
    synthesis thread (which cannot be killed) never overwrites a fallback voice written later.
    """
    onnx_path, json_path = _ensure_piper_voice_files(timeout_sec=timeout_sec)
    voice = _load_piper_voice(onnx_path, json_path)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    syn_cfg = None
    try:
        from piper_tts.config import SynthesisConfig  # type: ignore
        syn_cfg = SynthesisConfig(length_scale=_rate_to_length_scale(rate))
    except Exception:
        syn_cfg = None

    tmp_wav = out_wav.with_name(f'{out_wav.stem}.piper-{uuid.uuid4().hex[:10]}.wav')

    def _run() -> None:
        with wave.open(str(tmp_wav), 'wb') as wf:
            voice.synthesize_wav(text, wf, syn_config=syn_cfg)

    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    try:
        fut = pool.submit(_run)
        fut.result(timeout=timeout_sec)
        tmp_wav.replace(out_wav)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
        if tmp_wav.exists():
            try:
                tmp_wav.unlink()
            except OSError:
                pass

    if not out_wav.exists() or out_wav.stat().st_size <= 1024:
        raise RuntimeError(f'Piper output missing or too small: {out_wav}')


def _synth_espeak_wav(text: str, out_wav: Path, *, timeout_sec: float = 10.0) -> None:
    """Offline espeak-ng fallback (with pure-Python cadence WAV fallback if binary missing)."""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            ['espeak-ng', '-v', 'en-us', '-s', '165', '-w', str(out_wav), text],
            check=True,
            timeout=timeout_sec,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if out_wav.exists() and out_wav.stat().st_size > 1024:
            return
    except Exception as exc:
        print(f'[TTS] espeak-ng fallback warning ({type(exc).__name__}): {exc}', flush=True)

    # Pure-Python voiced-syllable placeholder when neither Piper nor espeak-ng binary is present.
    sr = 24000
    words = max(1, len((text or '').split()))
    dur = max(0.35, words / 2.75)
    n_samples = int(round(dur * sr))
    two_pi = 2.0 * math.pi
    pcm = array('h')
    for idx in range(n_samples):
        t = idx / sr
        env = 0.55 + 0.45 * math.sin(two_pi * 3.8 * t)
        val = (
            0.60 * math.sin(two_pi * 150.0 * t)
            + 0.28 * math.sin(two_pi * 300.0 * t)
            + 0.12 * math.sin(two_pi * 450.0 * t)
        ) * env
        pcm.append(max(-32000, min(32000, int(round(val * 4200)))))
    with wave.open(str(out_wav), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def _atempo_filter_chain(ratio: float) -> str:
    """Build a valid FFmpeg atempo filter chain (chaining factors if outside [0.5, 2.0])."""
    r = max(0.25, min(4.0, float(ratio)))
    parts: list[str] = []
    while r > 2.0:
        parts.append('atempo=2.0')
        r /= 2.0
    while r < 0.5:
        parts.append('atempo=0.5')
        r /= 0.5
    parts.append(f'atempo={r:.6f}')
    return ','.join(parts)


def normalize_wav_48k_stereo(src_path: Path, out_wav: Path, *, min_bytes: int = 1024) -> Path:
    """Decode any audio file into uniform 48,000 Hz, stereo (2ch), 16-bit PCM WAV."""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    _run_ffmpeg(
        '-i', str(src_path),
        '-ar', '48000', '-ac', '2', '-sample_fmt', 's16', '-c:a', 'pcm_s16le',
        str(out_wav),
    )
    if not out_wav.exists() or out_wav.stat().st_size <= min_bytes:
        raise RuntimeError(f'Normalized WAV missing or too small ({out_wav}): {out_wav.stat().st_size if out_wav.exists() else 0} bytes')
    return out_wav


_ONES_WORDS = (
    'zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine',
    'ten', 'eleven', 'twelve', 'thirteen', 'fourteen', 'fifteen', 'sixteen',
    'seventeen', 'eighteen', 'nineteen',
)
_TENS_WORDS = (
    '', '', 'twenty', 'thirty', 'forty', 'fifty', 'sixty', 'seventy', 'eighty', 'ninety',
)


def _int_to_words(n: int, *, hyphenate: bool = False) -> str:
    """Convert a non-negative integer (< 1 billion) into clean spoken English words."""
    if n < 0:
        return f'minus {_int_to_words(-n, hyphenate=hyphenate)}'
    if n < 20:
        return _ONES_WORDS[n]
    if n < 100:
        t, r = divmod(n, 10)
        sep = '-' if hyphenate else ' '
        return _TENS_WORDS[t] if r == 0 else f'{_TENS_WORDS[t]}{sep}{_ONES_WORDS[r]}'
    if n < 1000:
        h, r = divmod(n, 100)
        return f'{_ONES_WORDS[h]} hundred' if r == 0 else f'{_ONES_WORDS[h]} hundred {_int_to_words(r, hyphenate=hyphenate)}'
    if n < 1_000_000:
        th, r = divmod(n, 1000)
        return f'{_int_to_words(th, hyphenate=hyphenate)} thousand' if r == 0 else f'{_int_to_words(th, hyphenate=hyphenate)} thousand {_int_to_words(r, hyphenate=hyphenate)}'
    if n < 1_000_000_000:
        m, r = divmod(n, 1_000_000)
        return f'{_int_to_words(m, hyphenate=hyphenate)} million' if r == 0 else f'{_int_to_words(m, hyphenate=hyphenate)} million {_int_to_words(r, hyphenate=hyphenate)}'
    return str(n)


def normalize_tts_text(text: str) -> str:
    """Normalize currency ($12,000 -> twelve thousand dollars, $2.50 -> two dollars fifty), percentages, and homophones for TTS."""
    s = str(text or '')
    if not s:
        return s

    # Pre-TTS homophone & natural quantity phrasing cleanup
    s = re.sub(r'\bfor\s+percent\b', 'four percent', s, flags=re.IGNORECASE)
    s = re.sub(r'\bfor\s+thousand\b', 'four thousand', s, flags=re.IGNORECASE)
    s = re.sub(r'\bforward\s+liquidity\s+trap\b', 'four-word liquidity trap', s, flags=re.IGNORECASE)
    s = re.sub(r'(\d+(?:\.\d+)?)\s*%\s*cent\b', r'\1%', s, flags=re.IGNORECASE)
    s = re.sub(r'\$335\s+overdrafts?\b', 'three 35-dollar overdrafts', s, flags=re.IGNORECASE)
    s = re.sub(r'\b300\s*g\s+portions?\b', 'three 100-gram portions', s, flags=re.IGNORECASE)
    s = re.sub(r'\b400\s*g\s+portions?\b', 'four 100-gram portions', s, flags=re.IGNORECASE)

    def _repl_currency(m: re.Match[str]) -> str:
        num_raw = m.group(1).replace(',', '')
        suffix = (m.group(2) or '').lower()
        unit_per = (m.group(3) or '').lower()
        mult = 1000 if suffix == 'k' else (1_000_000 if suffix == 'm' else 1)
        try:
            val = float(num_raw) * mult
        except ValueError:
            return m.group(0)
        dollars = int(val)
        cents = round((val - dollars) * 100) if mult == 1 and '.' in num_raw else 0
        if cents >= 100:
            dollars += 1
            cents = 0
        if dollars == 0 and cents > 0:
            c_unit = 'cent' if cents == 1 else 'cents'
            out = f'{_int_to_words(cents, hyphenate=True)} {c_unit}'
        else:
            d_word = _int_to_words(dollars)
            d_unit = 'dollar' if dollars == 1 and cents == 0 else 'dollars'
            out = f'{d_word} {d_unit}'
            if cents > 0:
                out += f' {_int_to_words(cents, hyphenate=True)}'
        if unit_per in ('/yr', '/year'):
            out += ' per year'
        elif unit_per in ('/mo', '/month'):
            out += ' per month'
        elif unit_per in ('/wk', '/week'):
            out += ' per week'
        elif unit_per in ('/day',):
            out += ' per day'
        return out

    def _repl_pct(m: re.Match[str]) -> str:
        raw = m.group(1)
        if '.' in raw:
            whole, frac = raw.split('.', 1)
            w_txt = _int_to_words(int(whole), hyphenate=True)
            f_txt = ' '.join(_ONES_WORDS[int(ch)] for ch in frac if ch.isdigit())
            return f'{w_txt} point {f_txt} percent'
        return f'{_int_to_words(int(raw), hyphenate=True)} percent'

    s = re.sub(
        r'\$\s*((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)([kKmM])?(/(?:yr|year|mo|month|wk|week|day))?\b',
        _repl_currency,
        s,
    )
    s = re.sub(r'(\d+(?:\.\d+)?)\s*%', _repl_pct, s)
    return re.sub(r'\s{2,}', ' ', s).strip()


def _synth_local_wav(text: str, out_wav: Path, *, rate: str = '+0%') -> Path:
    """Synthesize locally via Piper ONNX -> espeak-ng fallback, normalized to 48kHz stereo 16-bit PCM WAV."""
    spoken = normalize_tts_text(text)
    raw_wav = out_wav.with_suffix('.local_raw.wav')
    try:
        _synth_piper_with_retry(spoken, raw_wav, rate=rate)
        normalize_wav_48k_stereo(raw_wav, out_wav, min_bytes=1024)
    finally:
        if raw_wav.exists():
            try:
                raw_wav.unlink()
            except OSError:
                pass
    return out_wav


async def _synth_edge_tts(text: str, voice: str, rate: str, pitch: str, out_path: Path) -> list[dict]:
    """Synthesize via edge-tts (en-US-AndrewNeural) with strict 12s timeout and 2 fast attempts (1s backoff)."""
    import edge_tts  # type: ignore

    spoken = normalize_tts_text(text)
    tmp_mp3 = out_path.with_suffix('.edge.mp3')
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            try:
                # edge-tts 7 reports sentence boundaries by default; ask for word boundaries so captions,
                # pauses and the Margin Rule card follow the real voice instead of an estimate.
                comm = edge_tts.Communicate(
                    spoken, voice=voice, rate=rate or '+2%', pitch=pitch or '+0Hz', boundary='WordBoundary',
                )
            except TypeError:
                comm = edge_tts.Communicate(spoken, voice=voice, rate=rate or '+2%', pitch=pitch or '+0Hz')
            boundaries: list[dict] = []
            audio_chunks = bytearray()

            async def _collect() -> None:
                async for chunk in comm.stream():
                    ctype = chunk.get('type')
                    if ctype == 'audio':
                        audio_chunks.extend(chunk.get('data') or b'')
                    elif ctype == 'WordBoundary':
                        off_s = float(chunk.get('offset', 0)) / 10_000_000.0
                        dur_s = float(chunk.get('duration', 0)) / 10_000_000.0
                        boundaries.append({
                            'word': str(chunk.get('text') or ''),
                            'start': round(off_s, 4),
                            'end': round(off_s + dur_s, 4),
                        })

            await asyncio.wait_for(_collect(), timeout=12.0)
            if len(audio_chunks) < 512:
                raise RuntimeError(f'edge-tts returned empty audio ({len(audio_chunks)} bytes).')
            tmp_mp3.parent.mkdir(parents=True, exist_ok=True)
            tmp_mp3.write_bytes(bytes(audio_chunks))
            if out_path.suffix.lower() == '.wav':
                normalize_wav_48k_stereo(tmp_mp3, out_path, min_bytes=1024)
            else:
                _run_ffmpeg('-i', str(tmp_mp3), str(out_path))
            return boundaries
        except Exception as exc:
            last_exc = exc
            if attempt == 0:
                await asyncio.sleep(1.0)
        finally:
            if tmp_mp3.exists():
                try:
                    tmp_mp3.unlink()
                except OSError:
                    pass
    raise RuntimeError(f'edge-tts failed after 2 attempts: {last_exc}')


async def _synth_tts(text: str, voice: str, rate: str, pitch: str, out_path: Path) -> list[dict]:
    """Synthesize speech via en-US-AndrewNeural primary (12s timeout) with instant offline Piper fallback."""
    global _EDGE_TTS_CIRCUIT_OPEN
    use_edge = bool(voice and str(voice).startswith('en-US-') and not _EDGE_TTS_CIRCUIT_OPEN)
    if use_edge:
        try:
            return await _synth_edge_tts(text, voice, rate, pitch, out_path)
        except Exception as exc:
            _EDGE_TTS_CIRCUIT_OPEN = True
            print(f'[TTS] edge-tts unavailable ({type(exc).__name__}: {exc}); switching to local Piper neural TTS.', flush=True)

    if out_path.suffix.lower() == '.wav':
        _synth_local_wav(text, out_path, rate=rate)
        return []
    tmp_wav = out_path.with_suffix('.local_48k.wav')
    try:
        _synth_local_wav(text, tmp_wav, rate=rate)
        _run_ffmpeg('-i', str(tmp_wav), str(out_path))
    finally:
        if tmp_wav.exists():
            try:
                tmp_wav.unlink()
            except OSError:
                pass
    return []


_DEFAULT_SYNTH_TTS = _synth_tts


def _synth_raw_for_pacing(text: str, voice: str, rate: str, pitch: str, raw_wav: Path) -> list[dict]:
    """Synthesize raw WAV for pacing: uses edge-tts primary when active, or fast local Piper fallback."""
    if _synth_tts is not _DEFAULT_SYNTH_TTS or (voice and str(voice).startswith('en-US-') and not _EDGE_TTS_CIRCUIT_OPEN):
        return asyncio.run(_synth_tts(text, voice, rate, pitch, raw_wav))
    spoken = normalize_tts_text(text)
    _synth_piper_with_retry(spoken, raw_wav, rate=rate)
    return []


def _caption_chunks(spoken, boundaries, beat_start, trim_start, speech_end, pause_sec=0.24):
    if not spoken or not boundaries:
        return []

    source_words = spoken.split()

    def normalized(word):
        return re.sub(r'[^\w]', '', word.casefold())

    # Preserve script punctuation if the provider's tokens map back to it one to one.
    if [normalized(word) for word in source_words] != [normalized(mark['word']) for mark in boundaries]:
        source_words = [mark['word'] for mark in boundaries]

    marks = []
    for word, boundary in zip(source_words, boundaries):
        start = min(speech_end, max(beat_start, beat_start + boundary['start'] - trim_start))
        end = min(speech_end, max(start, beat_start + boundary['end'] - trim_start))
        if start < end and word.strip():
            marks.append({'word': word, 'start': start, 'end': end})
    # The voice hears "twenty four dollars"; the caption should read "$24".
    from engine.renderer.caption_numbers import merge_number_words
    marks = merge_number_words(marks)

    chunks = []
    group = []
    for index, mark in enumerate(marks):
        group.append(mark)
        next_mark = marks[index + 1] if index + 1 < len(marks) else None
        is_margin_rule_end = (
            (len(group) == 2 and normalized(group[0]['word']) == 'margin' and normalized(group[1]['word']) == 'rule')
            or (len(group) == 1 and normalized(group[0]['word']) == 'marginrule')
        )
        if is_margin_rule_end:
            if normalized(mark['word']) == 'rule' and not mark['word'].endswith(':'):
                mark['word'] = mark['word'] + ':'
            end = min(next_mark['start'], speech_end) if next_mark else speech_end
            chunks.append({
                'text': ' '.join(word['word'] for word in group),
                'start': group[0]['start'],
                'end': end,
                'words': group,
                'is_margin_rule': True,
            })
            group = []
            continue

        sentence_end = mark['word'].rstrip('”’"\')]}').endswith(('.', '?', '!', '…'))
        gap = next_mark is None or next_mark['start'] - mark['end'] >= pause_sec
        if not (gap or sentence_end or len(group) == 3):
            continue
        limit = min(speech_end, next_mark['start']) if next_mark else speech_end
        end = min(limit, mark['end'] + 0.09) if gap or sentence_end else limit
        # Avoid single-word flicker without ever merging across 'Margin Rule:'.
        if len(group) == 1 and chunks and not chunks[-1].get('is_margin_rule'):
            prev = chunks[-1]
            prev_words = prev['words']
            prev_ended_sentence = prev_words[-1]['word'].rstrip('”’"\')]}').endswith(('.', '?', '!', '…'))
            if not prev_ended_sentence and (group[0]['start'] - prev_words[-1]['end']) < 0.75:
                if len(prev_words) == 2:
                    prev_words.append(group[0])
                    prev['text'] = ' '.join(w['word'] for w in prev_words)
                    prev['end'] = end
                    group = []
                    continue
                if len(prev_words) == 3:
                    moved = prev_words.pop()
                    prev['text'] = ' '.join(w['word'] for w in prev_words)
                    prev['end'] = moved['start']
                    group.insert(0, moved)
        chunks.append({
            'text': ' '.join(word['word'] for word in group),
            'start': group[0]['start'],
            'end': end,
            'words': group,
        })
        group = []
    return chunks


def _run_ffmpeg(*args):
    subprocess.run([ffmpeg_bin(), '-hide_banner', '-loglevel', 'error', '-y', *args], check=True)


def speech_levels(wav_path, fps):
    """Measure the dry voice amplitude envelope normalized adaptively per segment."""
    with wave.open(str(wav_path), 'rb') as source:
        ch = max(1, source.getnchannels())
        raw = array('h', source.readframes(source.getnframes()))
        rate = source.getframerate()
    if ch == 1:
        samples = raw
    else:
        samples = array('h', (
            max(-32768, min(32767, sum(raw[i:i + ch]) // ch))
            for i in range(0, len(raw) - ch + 1, ch)
        ))
    rms_vals = []
    for frame in range(math.ceil(len(samples) * fps / rate)):
        chunk = samples[round(frame * rate / fps):round((frame + 1) * rate / fps)]
        rms_vals.append(math.sqrt(sum(x * x for x in chunk) / max(1, len(chunk))))
    non_silent = sorted(v for v in rms_vals if v > 120.0)
    peak = non_silent[min(len(non_silent) - 1, round(len(non_silent) * 0.92))] if non_silent else 3200.0
    scale = max(1800.0, peak * 0.95)
    return [min(1.0, max(0.0, (v - 110.0) / scale)) ** 0.78 for v in rms_vals]


def detect_rhythm_beats(wav_path: Path, *, min_gap_sec: float = 0.24) -> list[float]:
    """Detect speech/BGM onset & beat timestamps using librosa when available, else pure-stdlib WAV flux."""
    if not wav_path.exists():
        return []
    try:
        import librosa  # type: ignore

        y, sr = librosa.load(str(wav_path), sr=None, mono=True)
        onsets = librosa.onset.onset_detect(y=y, sr=sr, units='time', backtrack=False)
        _, beats = librosa.beat.beat_track(y=y, sr=sr, units='time')
        combined = sorted({round(float(t), 3) for t in list(onsets) + list(beats) if t >= 0.0})
        filtered: list[float] = []
        for t in combined:
            if not filtered or t - filtered[-1] >= min_gap_sec:
                filtered.append(t)
        return filtered
    except ImportError:
        pass
    except Exception:
        pass

    with wave.open(str(wav_path), 'rb') as source:
        samples = array('h', source.readframes(source.getnframes()))
        rate = max(1, source.getframerate())
    win = max(1, round(rate * 0.05))
    energies: list[float] = []
    for i in range(0, len(samples), win):
        seg = samples[i:i + win]
        if seg:
            energies.append(math.sqrt(sum(x * x for x in seg) / len(seg)))
    if len(energies) < 3:
        return []
    flux = [max(0.0, energies[i] - energies[i - 1]) for i in range(1, len(energies))]
    mean_flux = sum(flux) / max(1, len(flux))
    thresh = max(180.0, mean_flux * 1.45)
    peaks: list[float] = []
    for idx in range(1, len(flux) - 1):
        if flux[idx] >= thresh and flux[idx] >= flux[idx - 1] and flux[idx] >= flux[idx + 1]:
            t = round((idx + 1) * 0.05, 3)
            if not peaks or t - peaks[-1] >= min_gap_sec:
                peaks.append(t)
    return peaks


def snap_to_beat(t: float, beat_times: list[float], max_snap: float = 0.14) -> float:
    """Snap a transition, card reveal, or counter tick onto the nearest rhythm beat within max_snap."""
    if not beat_times:
        return t
    nearest = min(beat_times, key=lambda b: abs(b - t))
    return nearest if abs(nearest - t) <= max_snap else t


def trim_and_pace_segment(
    src_path: Path,
    out_wav: Path,
    boundaries: list[dict],
    *,
    lead_pad: float = 0.04,
    tail_pad: float = 0.10,
    max_breath_sec: float = 0.11,
    tempo: float = 1.06,
    sample_rate: str = '44100',
    extra_filters: list[str] | None = None,
    preserve_natural_pauses: bool = False,
) -> tuple[list[dict], float]:
    """Pace continuous TTS speech (preserving native punctuation pauses when preserve_natural_pauses=True)."""
    if not boundaries:
        filters = [f'atempo={max(0.5, min(2.0, float(tempo))):.4f}'] if abs(tempo - 1.0) > 1e-3 else []
        if extra_filters:
            filters.extend(extra_filters)
        cmd = ['-i', str(src_path)]
        if filters:
            cmd.extend(['-af', ','.join(filters)])
        cmd.extend(['-ar', str(sample_rate), '-ac', '1', str(out_wav)])
        _run_ffmpeg(*cmd)
        return [], 0.0

    eff_tempo = max(1.0, min(1.08, float(tempo))) if float(tempo) > 1.0 else 1.0
    trim_start = max(0.0, float(boundaries[0]['start']) - lead_pad)
    last_end = float(boundaries[-1]['end']) + tail_pad

    if preserve_natural_pauses:
        # Single continuous pass: preserve native TTS pitch, room tone, and punctuation prosody without slicing.
        filters = [f'atrim=start={trim_start:.6f}:end={last_end:.6f}', 'asetpts=PTS-STARTPTS']
        if abs(eff_tempo - 1.0) > 1e-3:
            filters.append(f'atempo={eff_tempo:.4f}')
        if extra_filters:
            filters.extend(extra_filters)
        adj_trim = trim_start / eff_tempo
        adjusted_marks = [
            {
                **mark,
                'start': round(max(0.0, float(mark['start']) / eff_tempo), 4),
                'end': round(max(float(mark['start']) / eff_tempo + 0.01, float(mark['end']) / eff_tempo), 4),
            }
            for mark in boundaries
        ]
        first_rel = adjusted_marks[0]['start'] - adj_trim
        pre_pad = max(0.0, float(lead_pad) - first_rel) if float(lead_pad) >= 0.06 else 0.0
        if pre_pad > 0.004:
            pad_samples = round(pre_pad * int(sample_rate))
            filters.append(f'adelay={pad_samples}S:all=1')
            adjusted_marks = [
                {
                    **m,
                    'start': round(m['start'] + pre_pad, 4),
                    'end': round(m['end'] + pre_pad, 4),
                }
                for m in adjusted_marks
            ]
        _run_ffmpeg(
            '-i', str(src_path),
            '-af', ','.join(filters),
            '-ar', str(sample_rate), '-ac', '1', str(out_wav),
        )
        return adjusted_marks, adj_trim

    breath = max(0.08, min(0.14, float(max_breath_sec)))
    # Legacy tight-breath path: clamp overly long internal dead gaps (>0.14s) without injecting digital silence.
    spans: list[tuple[float, float]] = []
    shifts: list[float] = [0.0]
    seg_start = trim_start
    cum_removed = 0.0
    for idx in range(len(boundaries) - 1):
        cur_end = float(boundaries[idx]['end'])
        nxt_start = float(boundaries[idx + 1]['start'])
        gap = nxt_start - cur_end
        max_pre_gap = 0.14 * eff_tempo
        if gap > max_pre_gap:
            target_pre = breath * eff_tempo
            keep_pre = cur_end + target_pre * 0.5
            resume_at = nxt_start - target_pre * 0.5
            if resume_at > keep_pre + 0.01:
                spans.append((seg_start, keep_pre))
                cum_removed += resume_at - keep_pre
                seg_start = resume_at
        shifts.append(cum_removed)
    spans.append((seg_start, last_end))

    chain: list[str] = []
    concat_refs: list[str] = []
    for s_idx, (sp_a, sp_b) in enumerate(spans):
        chain.append(f'[0:a]atrim=start={sp_a:.6f}:end={sp_b:.6f},asetpts=PTS-STARTPTS[s{s_idx}]')
        concat_refs.append(f'[s{s_idx}]')
    if len(concat_refs) == 1:
        merged_ref = '[s0]'
    else:
        chain.append(f"{''.join(concat_refs)}concat=n={len(concat_refs)}:v=0:a=1[cat]")
        merged_ref = '[cat]'

    tail_filters: list[str] = []
    if abs(eff_tempo - 1.0) > 1e-3:
        tail_filters.append(f'atempo={eff_tempo:.4f}')
    if extra_filters:
        tail_filters.extend(extra_filters)

    if tail_filters:
        chain.append(f"{merged_ref}{','.join(tail_filters)}[outa]")
        map_ref = '[outa]'
    else:
        map_ref = merged_ref

    _run_ffmpeg(
        '-i', str(src_path),
        '-filter_complex', ';'.join(chain),
        '-map', map_ref,
        '-ar', str(sample_rate), '-ac', '1', str(out_wav),
    )

    adjusted_marks: list[dict] = []
    for mark, cut_before in zip(boundaries, shifts):
        adj_s = max(0.0, (float(mark['start']) - cut_before) / eff_tempo)
        adj_e = max(adj_s + 0.01, (float(mark['end']) - cut_before) / eff_tempo)
        adjusted_marks.append({**mark, 'start': round(adj_s, 4), 'end': round(adj_e, 4)})
    adj_trim_start = trim_start / eff_tempo
    return adjusted_marks, adj_trim_start


def adjust_tts_rate(base_rate: str, delta_pct: int) -> str:
    """Shift an edge-tts rate string like '+0%' by delta_pct (clamped to [-20%, +20%])."""
    m = re.match(r'^([+\-]?)(\d+)%$', str(base_rate or '+0%').strip())
    cur = int(m.group(2)) * (-1 if m and m.group(1) == '-' else 1) if m else 0
    nxt = max(-20, min(20, cur + int(delta_pct)))
    return f'{nxt:+d}%'


def generate_procedural_ambient_bed(
    out_wav: Path,
    duration_sec: float,
    *,
    sample_rate: int = 24000,
    rms_db: float = -32.0,
    duck_windows: list[tuple[float, float]] | None = None,
    swell_windows: list[tuple[float, float]] | None = None,
    fade_sec: float = 0.30,
    swell_db: float = 2.5,
) -> Path:
    """Generate a continuous -32 dB warm harmonic pulse bed with smooth 0.30s pause swells (zero dropouts)."""
    sr = max(8000, int(sample_rate))
    dur = max(0.2, float(duration_sec))
    n_samples = int(round(dur * sr))
    target_rms = 32767.0 * (10.0 ** (float(rms_db) / 20.0))
    d_windows = [(max(0.0, float(a)), max(0.0, float(b))) for a, b in (duck_windows or []) if b > a]
    s_windows = [(max(0.0, float(a)), max(0.0, float(b))) for a, b in (swell_windows or []) if b > a]
    fade_s = max(0.05, float(fade_sec))
    swell_mult = 10.0 ** (max(0.0, float(swell_db)) / 20.0)
    speech_base_mult = 0.88  # ~ -33.1 dB under voice, swelling to ~ -30.5 dB during pauses
    duck_floor_mult = 0.50   # ~ -38 dB minimum floor (strictly inside [-45, -26] dBFS)
    edge_fade = min(0.02, dur * 0.05)

    try:
        import numpy as np  # type: ignore

        t_arr = np.arange(n_samples, dtype=np.float32) / float(sr)
        two_pi = np.float32(2.0 * math.pi)
        lfo = np.float32(0.84) + np.float32(0.16) * np.sin(two_pi * np.float32(1.6) * t_arr)
        raw_arr = (
            np.float32(0.58) * np.sin(two_pi * np.float32(130.81) * t_arr)
            + np.float32(0.30) * np.sin(two_pi * np.float32(196.00) * t_arr)
            + np.float32(0.12) * np.sin(two_pi * np.float32(261.63) * t_arr)
        ) * lfo
        cur_rms = float(np.sqrt(np.mean(raw_arr.astype(np.float64) ** 2))) or 1.0
        gain = float(target_rms / cur_rms)

        env = np.full(n_samples, speech_base_mult, dtype=np.float32)
        if edge_fade > 0.0:
            edge_n = min(n_samples, max(1, int(round(edge_fade * sr))))
            ramp_in = 0.5 * (1.0 - np.cos(np.pi * t_arr[:edge_n] / edge_fade))
            env[:edge_n] *= ramp_in.astype(np.float32)
            ramp_out = 0.5 * (1.0 - np.cos(np.pi * np.maximum(0.0, dur - t_arr[-edge_n:]) / edge_fade))
            env[-edge_n:] *= ramp_out.astype(np.float32)

        if s_windows:
            swell_u = np.zeros(n_samples, dtype=np.float32)
            for w0, w1 in s_windows:
                i0 = max(0, min(n_samples, int(round((w0 - fade_s) * sr))))
                i1 = max(0, min(n_samples, int(round(w0 * sr))))
                i2 = max(0, min(n_samples, int(round(w1 * sr))))
                i3 = max(0, min(n_samples, int(round((w1 + fade_s) * sr))))
                if i1 > i0:
                    u = (t_arr[i0:i1] - (w0 - fade_s)) / fade_s
                    swell_u[i0:i1] = np.maximum(swell_u[i0:i1], 0.5 * (1.0 - np.cos(np.pi * u)))
                if i2 > i1:
                    swell_u[i1:i2] = 1.0
                if i3 > i2:
                    u = (t_arr[i2:i3] - w1) / fade_s
                    swell_u[i2:i3] = np.maximum(swell_u[i2:i3], 0.5 * (1.0 + np.cos(np.pi * u)))
            env = env + (swell_mult - env) * swell_u

        for w0, w1 in d_windows:
            i0 = max(0, min(n_samples, int(round((w0 - fade_s) * sr))))
            i1 = max(0, min(n_samples, int(round(w0 * sr))))
            i2 = max(0, min(n_samples, int(round(w1 * sr))))
            i3 = max(0, min(n_samples, int(round((w1 + fade_s) * sr))))
            if i1 > i0:
                u = (t_arr[i0:i1] - (w0 - fade_s)) / fade_s
                d_u = 0.5 * (1.0 - np.cos(np.pi * u))
                env[i0:i1] = np.minimum(env[i0:i1], env[i0:i1] + (duck_floor_mult - env[i0:i1]) * d_u)
            if i2 > i1:
                env[i1:i2] = np.minimum(env[i1:i2], duck_floor_mult)
            if i3 > i2:
                u = (t_arr[i2:i3] - w1) / fade_s
                d_u = 0.5 * (1.0 + np.cos(np.pi * u))
                env[i2:i3] = np.minimum(env[i2:i3], env[i2:i3] + (duck_floor_mult - env[i2:i3]) * d_u)

        scaled = np.clip(np.rint(raw_arr * gain * env), -32000, 32000).astype('<i2')
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out_wav), 'wb') as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(scaled.tobytes())
        return out_wav
    except ImportError:
        pass

    # Pure-Python fallback when numpy is unavailable
    raw_vals: list[float] = []
    two_pi = 2.0 * math.pi
    for idx in range(n_samples):
        t = idx / sr
        lfo = 0.84 + 0.16 * math.sin(two_pi * 1.6 * t)
        sig = (
            0.58 * math.sin(two_pi * 130.81 * t)
            + 0.30 * math.sin(two_pi * 196.00 * t)
            + 0.12 * math.sin(two_pi * 261.63 * t)
        ) * lfo
        raw_vals.append(sig)

    mean_sq = sum(v * v for v in raw_vals) / max(1, len(raw_vals))
    cur_rms = math.sqrt(mean_sq) if mean_sq > 0 else 1.0
    gain = target_rms / cur_rms

    pcm = array('h')
    for idx, val in enumerate(raw_vals):
        t = idx / sr
        env = speech_base_mult
        if t < edge_fade:
            env *= 0.5 * (1.0 - math.cos(math.pi * t / edge_fade))
        elif t > dur - edge_fade:
            env *= 0.5 * (1.0 - math.cos(math.pi * max(0.0, dur - t) / edge_fade))

        swell_u = 0.0
        for w0, w1 in s_windows:
            if w0 <= t <= w1:
                swell_u = 1.0
                break
            if w0 - fade_s <= t < w0:
                u = (t - (w0 - fade_s)) / fade_s
                swell_u = max(swell_u, 0.5 * (1.0 - math.cos(math.pi * u)))
            elif w1 < t <= w1 + fade_s:
                u = (t - w1) / fade_s
                swell_u = max(swell_u, 0.5 * (1.0 + math.cos(math.pi * u)))
        if swell_u > 0.0:
            env = env + (swell_mult - env) * swell_u

        for w0, w1 in d_windows:
            if w0 <= t <= w1:
                env = min(env, duck_floor_mult)
                break
            if w0 - fade_s <= t < w0:
                u = (t - (w0 - fade_s)) / fade_s
                d_u = 0.5 * (1.0 - math.cos(math.pi * u))
                env = min(env, env + (duck_floor_mult - env) * d_u)
            elif w1 < t <= w1 + fade_s:
                u = (t - w1) / fade_s
                d_u = 0.5 * (1.0 + math.cos(math.pi * u))
                env = min(env, env + (duck_floor_mult - env) * d_u)

        sample = max(-32000, min(32000, int(round(val * gain * env))))
        pcm.append(sample)

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return out_wav


def generate_procedural_sfx_track(
    out_wav: Path,
    duration_sec: float,
    *,
    sample_rate: int = 24000,
    whoosh_times: list[float] | None = None,
    chime_times: list[float] | None = None,
) -> Path:
    """Synthesize pure-Python procedural UI cues (-20 dB air whoosh on transitions, -18 dB muted chime on payoffs)."""
    sr = max(8000, int(sample_rate))
    dur = max(0.2, float(duration_sec))
    n_samples = int(round(dur * sr))
    buf = [0.0] * n_samples
    two_pi = 2.0 * math.pi

    # Deterministic LCG for soft air whoosh noise
    whoosh_amp = 32767.0 * (10.0 ** (-20.0 / 20.0))
    for wt in (whoosh_times or []):
        if wt < 0 or wt >= dur:
            continue
        start_i = int(round(wt * sr))
        span_i = int(round(0.18 * sr))
        seed = 1337 + start_i
        lp = 0.0
        for k in range(span_i):
            pos = start_i + k
            if pos >= n_samples:
                break
            seed = (1664525 * seed + 1013904223) & 0xFFFFFFFF
            white = (seed / 2147483648.0) - 1.0
            lp = 0.86 * lp + 0.14 * white
            env = math.sin(math.pi * k / max(1, span_i - 1)) ** 1.4
            buf[pos] += lp * env * whoosh_amp

    # Warm muted chime (-18 dB peak) on chart payoff reveals
    chime_amp = 32767.0 * (10.0 ** (-18.0 / 20.0))
    for ct in (chime_times or []):
        if ct < 0 or ct >= dur:
            continue
        start_i = int(round(ct * sr))
        span_i = int(round(0.36 * sr))
        for k in range(span_i):
            pos = start_i + k
            if pos >= n_samples:
                break
            tk = k / sr
            attack = min(1.0, tk / 0.012)
            decay = math.exp(-tk * 8.5)
            tone = 0.68 * math.sin(two_pi * 523.25 * tk) + 0.32 * math.sin(two_pi * 783.99 * tk)
            buf[pos] += tone * attack * decay * chime_amp

    pcm = array('h', (max(-32000, min(32000, int(round(v)))) for v in buf))
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return out_wav


def mix_soundtrack(
    concat_txt,
    out_aac,
    sr,
    beats,
    duration,
    sound_design,
    rhythm_beats=None,
    rhythmic_bed_db: float = -32.0,
    duck_windows: list[tuple[float, float]] | None = None,
    swell_windows: list[tuple[float, float]] | None = None,
    whoosh_times: list[float] | None = None,
    chime_times: list[float] | None = None,
    procedural_bed: bool = False,
):
    inputs = ['-f', 'concat', '-safe', '0', '-i', str(concat_txt)]
    if sound_design:
        if procedural_bed or swell_windows or duck_windows or whoosh_times or chime_times:
            work_dir = Path(out_aac).parent
            bed_wav = work_dir / f'{Path(out_aac).stem}_proc_bed.wav'
            sfx_wav = work_dir / f'{Path(out_aac).stem}_proc_sfx.wav'
            eff_bed_db = max(-36.0, min(-30.0, float(rhythmic_bed_db)))
            generate_procedural_ambient_bed(
                bed_wav,
                duration,
                sample_rate=24000,
                rms_db=eff_bed_db,
                duck_windows=duck_windows,
                swell_windows=swell_windows,
                fade_sec=0.30,
            )
            generate_procedural_sfx_track(
                sfx_wav,
                duration,
                sample_rate=24000,
                whoosh_times=whoosh_times,
                chime_times=chime_times,
            )
            inputs += ['-i', str(bed_wav), '-i', str(sfx_wav)]
            chain = [
                '[0:a][1:a][2:a]amix=inputs=3:duration=first:normalize=0,alimiter=limit=0.88:level=0:latency=1[mix]',
            ]
            inputs += ['-filter_complex', ';'.join(chain), '-map', '[mix]']
            _run_ffmpeg(*inputs, '-c:a', 'aac', '-b:a', '192k', '-ar', sr, '-ac', '2', str(out_aac))
            return
        # Band-limited room tone + optional -28 dB royalty-free minimalist rhythmic pulse bed + editorial micro-SFX.
        bed_db = max(-36.0, min(-20.0, float(rhythmic_bed_db)))
        inputs += [
            '-f', 'lavfi', '-i', f'anoisesrc=color=pink:a=0.0040:d={duration}:seed=17',
            '-f', 'lavfi', '-i', f'sine=f=130.81:sample_rate={sr}:d={duration}',
            '-f', 'lavfi', '-i', f'sine=f=196.00:sample_rate={sr}:d={duration}',
        ]
        chain = [
            '[1:a]lowpass=f=680[room]',
            f'[2:a][3:a]amix=inputs=2:duration=first:normalize=0,tremolo=f=2.0:d=0.45,lowpass=f=360,highpass=f=65,volume={bed_db:.1f}dB[bed]',
        ]
        tracks = ['[0:a]', '[room]', '[bed]']
        cues = {
            'hook': 'anoisesrc=color=white:a=0.016:d=0.09:seed=11,bandpass=f=1800:w=900',       # paper flick
            'escalation': 'anoisesrc=color=white:a=0.022:d=0.14:seed=21,highpass=f=2400',     # paper/whoosh
            'pause': 'sine=f=170:d=0.10,volume=0.22',                                         # soft breath
            'revelation': 'sine=f=760:d=0.065,volume=0.16',                                   # crisp tick
            'payoff': 'sine=f=135:d=0.09,volume=0.28',                                        # stamp thud
        }
        cue_idx = 0
        for beat in beats:
            tone = cues.get(beat.get('story_role'))
            if tone:
                at = round(max(0.0, beat['start']) * 1000)
                chain.append(f'{tone},afade=t=in:d=0.006,afade=t=out:st=0.016:d=0.055,adelay={at}[cue{cue_idx}]')
                tracks.append(f'[cue{cue_idx}]')
                cue_idx += 1
            if beat.get('story_role') == 'revelation':
                # Add subtle counter ticks aligned to rhythm beats during the math reveal (capped at 4 ticks).
                beat_end = beat.get('end', beat['start'] + 2.0)
                rev_beats = [b for b in (rhythm_beats or []) if beat['start'] + 0.20 <= b <= beat_end - 0.15][:4]
                if not rev_beats:
                    span = max(0.4, beat_end - beat['start'])
                    rev_beats = [beat['start'] + span * k / 4.0 for k in (1, 2, 3)]
                for tb in rev_beats:
                    at = round(tb * 1000)
                    chain.append(
                        f'sine=f=980:d=0.032,volume=0.09,afade=t=in:d=0.003,afade=t=out:st=0.008:d=0.022,adelay={at}[cue{cue_idx}]'
                    )
                    tracks.append(f'[cue{cue_idx}]')
                    cue_idx += 1
        chain.append(''.join(tracks) + f'amix=inputs={len(tracks)}:duration=first:normalize=0,alimiter=limit=0.95:level=0:latency=1[mix]')
        inputs += ['-filter_complex', ';'.join(chain), '-map', '[mix]']
    _run_ffmpeg(*inputs, '-c:a', 'aac', '-b:a', '192k', '-ar', sr, '-ac', '2', str(out_aac))


def _build_outro_audio(cfg, audio_cfg, work_dir, body_duration, fps,
                       *, tail_breath_sec: float = 0.0, loop_settle_sec: float = 0.0):
    max_dur = float(cfg.get('max_duration_sec', 7.0))
    if not 0 < cfg['transition_sec'] <= max_dur:
        raise ValueError('Outro transition must fit inside the outro duration.')

    spoken = cfg['spoken_text'].strip()
    if re.match(r'^margin\s+rule\b', spoken, re.IGNORECASE):
        spoken = re.sub(r'^margin\s+rule\b(?:\s*[:\-–—])?\s*', 'Margin Rule: ', spoken, count=1, flags=re.IGNORECASE)
    if not spoken:
        raise ValueError('Outro narration text is empty.')
    tempo = float(audio_cfg.get('pacing_tempo', 1.06))
    paced_wav = work_dir / 'outro_paced.wav'
    eff_tail_breath = max(0.0, float(tail_breath_sec))
    eff_loop_settle = max(0.0, float(loop_settle_sec))
    adj_marks, first_word = synth_sentence_paced_audio(
        spoken,
        paced_wav,
        voice=audio_cfg['tts_voice'],
        rate=audio_cfg.get('hook_rate', audio_cfg.get('tts_rate', '+0%')),
        pitch=audio_cfg.get('tts_pitch', '+0Hz'),
        work_dir=work_dir,
        prefix='outro',
        lead_pad=0.0,
        tail_pad=max(0.05, eff_tail_breath),
        tempo=tempo,
        sample_rate=str(audio_cfg['sample_rate']),
        inter_sentence_pause_sec=float(audio_cfg.get('inter_sentence_pcm_pause_sec', 0.360)),
        margin_rule_pause_sec=float(audio_cfg.get('margin_rule_pcm_pause_sec', 0.440)),
        after_margin_rule_pause_sec=float(audio_cfg.get('after_margin_rule_pcm_pause_sec', 0.400)),
        human_cadence=bool(audio_cfg.get('human_cadence', False)),
    )
    wav_dur = _ffprobe_duration(paced_wav)
    raw_tail = measure_trailing_silence_sec(paced_wav, threshold_db=-40.0)
    sound_end = max(0.15, wav_dur - raw_tail) if wav_dur > raw_tail + 0.05 else max(0.15, wav_dur)
    last_word = max(0.15, adj_marks[-1]['end'] - first_word) if adj_marks else sound_end

    if eff_loop_settle > 0.0 or eff_tail_breath > 0.0:
        breath_end = min(wav_dur, last_word + max(0.045, eff_tail_breath))
        target_end = last_word + max(eff_loop_settle, eff_tail_breath)
        min_card = float(cfg.get('min_duration_sec', 0.0))
        if min_card > 0.0:
            target_end = max(min_card, target_end)
        outro_frames = max(1, round(target_end * fps))
        outro_sec = outro_frames / fps
        if outro_sec > max_dur:
            outro_ratio = max(1.0, min(1.35, outro_sec / max(0.5, max_dur - 0.1)))
            scaled_outro = work_dir / 'outro_paced_scaled.wav'
            _run_ffmpeg('-i', str(paced_wav), '-af', _atempo_filter_chain(outro_ratio), '-ar', str(audio_cfg['sample_rate']), '-ac', '1', str(scaled_outro))
            paced_wav = scaled_outro
            wav_dur = _ffprobe_duration(paced_wav)
            adj_marks = [{**m, 'start': round(m['start'] / outro_ratio, 4), 'end': round(m['end'] / outro_ratio, 4)} for m in adj_marks]
            first_word = first_word / outro_ratio
            last_word = last_word / outro_ratio
            breath_end = min(wav_dur, last_word + max(0.045, eff_tail_breath))
            outro_frames = min(max(1, round(max_dur * fps)), max(1, round((last_word + max(eff_loop_settle, eff_tail_breath)) * fps)))
            outro_sec = outro_frames / fps
        outro_start = math.ceil(body_duration * fps - 1e-8) / fps
        sr = int(audio_cfg['sample_rate'])
        pad_samples = max(0, round((outro_start - body_duration) * sr))
        whole_len = pad_samples + round(outro_sec * sr)
        outro = work_dir / 'outro.wav'
        fade_start = max(last_word, breath_end - 0.06)
        fade_dur = max(0.02, breath_end - fade_start)
        filters = (
            f'atrim=end={breath_end:.6f},'
            f'afade=t=out:st={fade_start:.6f}:d={fade_dur:.6f},'
            f'adelay={pad_samples}S:all=1,'
            f'apad=whole_len={whole_len},'
            f'atrim=end_sample={whole_len}'
        )
        _run_ffmpeg('-i', str(paced_wav), '-af', filters, '-ar', str(sr), '-ac', '1', str(outro))
        tail_ms = 45.0
    else:
        # Trim trailing silence strictly under 80 ms (target ~45 ms, quantized to video frame).
        target_end = sound_end + 0.045
        min_card = float(cfg.get('min_duration_sec', 0.0))
        if min_card > 0.0:
            target_end = max(min_card, target_end)
        outro_frames = max(1, round(target_end * fps))
        outro_sec = outro_frames / fps
        if outro_sec > max_dur:
            outro_ratio = max(1.0, min(1.35, outro_sec / max(0.5, max_dur - 0.1)))
            scaled_outro = work_dir / 'outro_paced_scaled.wav'
            _run_ffmpeg('-i', str(paced_wav), '-af', _atempo_filter_chain(outro_ratio), '-ar', str(audio_cfg['sample_rate']), '-ac', '1', str(scaled_outro))
            paced_wav = scaled_outro
            wav_dur = _ffprobe_duration(paced_wav)
            adj_marks = [{**m, 'start': round(m['start'] / outro_ratio, 4), 'end': round(m['end'] / outro_ratio, 4)} for m in adj_marks]
            first_word = first_word / outro_ratio
            last_word = last_word / outro_ratio
            outro_sec = min(max_dur, max(0.2, wav_dur))
            outro_frames = max(1, round(outro_sec * fps))
            outro_sec = outro_frames / fps

        outro_start = math.ceil(body_duration * fps - 1e-8) / fps
        sr = int(audio_cfg['sample_rate'])
        pad_samples = max(0, round((outro_start - body_duration) * sr))
        whole_len = pad_samples + round(outro_sec * sr)
        outro = work_dir / 'outro.wav'
        filters = (
            f'atrim=end={outro_sec:.6f},'
            f'adelay={pad_samples}S:all=1,'
            f'apad=whole_len={whole_len},'
            f'atrim=end_sample={whole_len}'
        )
        _run_ffmpeg('-i', str(paced_wav), '-af', filters, '-ar', str(sr), '-ac', '1', str(outro))
        tail_ms = round(measure_trailing_silence_sec(outro, threshold_db=-38.0) * 1000.0, 1)

    rel_marks = [
        {'word': m['word'], 'start': round(m['start'] - first_word, 4), 'end': round(m['end'] - first_word, 4)}
        for m in adj_marks
    ]
    (work_dir / 'outro_marks.json').write_text(json.dumps(rel_marks), encoding='utf-8')
    outro_levels = [round(v, 3) for v in speech_levels(outro, fps)]
    (work_dir / 'outro_levels.json').write_text(json.dumps(outro_levels), encoding='utf-8')
    (work_dir / 'outro_tail_silence_ms.json').write_text(
        json.dumps({'trailing_silence_ms': tail_ms}),
        encoding='utf-8',
    )
    return outro, outro_start, outro_start + outro_sec


def split_spoken_sentences(text: str) -> list[str]:
    """Split narration ONLY at full sentence boundaries ([.!?]) and immediately after 'Margin Rule:'."""
    cleaned = re.sub(r'\s+', ' ', (text or '').strip())
    if not cleaned:
        return []
    raw_parts = [p.strip() for p in re.split(r'(?<=(?<!\.)[.!?])\s+', cleaned) if p.strip()]
    out: list[str] = []
    for part in (raw_parts or [cleaned]):
        mr = re.match(r'^(margin\s+rule\s*:)\s+(.+)$', part, re.IGNORECASE)
        if mr:
            out.append('Margin Rule:')
            out.append(mr.group(2).strip())
        else:
            out.append(part)
    return out


def _is_margin_rule_header(text: str) -> bool:
    return bool(re.fullmatch(r'margin\s+rule:?', (text or '').strip(), re.IGNORECASE))


def split_human_phrases(text: str) -> list[str]:
    """Sentences to synthesize one at a time, with "Margin Rule:" kept in the same breath as its rule.

    Saying the label and the rule in one utterance lets the voice make its own short colon pause,
    instead of two separate recordings with dead air between them.
    """
    out: list[str] = []
    for sentence in split_spoken_sentences(text):
        if out and _is_margin_rule_header(out[-1]):
            out[-1] = f'Margin Rule: {sentence}'
        else:
            out.append(sentence)
    return out


# Pause a person leaves at punctuation inside a sentence (seconds, before tempo).
_INNER_PAUSE_SEC = {',': 0.26, ';': 0.32, ':': 0.32, '—': 0.32, '–': 0.32}
_BREATH_WORD_RE = re.compile(r'^(?:and|but|so|while|because|which|then|until|unless|or)$', re.IGNORECASE)


def human_pause_after(prev: str, nxt: str, *, base: float = 0.48) -> float:
    """Seconds of silence between two sentences, chosen the way a person would leave them.

    Not a metronome: longer after a question or before a number lands, a little shorter after a
    very short sentence, and a small deterministic wobble so gaps never repeat exactly.
    """
    prev_s, nxt_s = (prev or '').strip(), (nxt or '').strip()
    gap = base
    if re.match(r'^margin\s+rule\b', nxt_s, re.IGNORECASE):
        gap += 0.16
    if prev_s.endswith('?'):
        gap += 0.14
    elif prev_s.endswith('!'):
        gap += 0.05
    if re.match(r'^(?:so|that|which|now|but|here)\b', nxt_s, re.IGNORECASE) or re.search(r'[$%\d]', nxt_s[:20]):
        gap += 0.06
    if len(prev_s.split()) <= 5:
        gap -= 0.08
    wobble = ((sum(map(ord, prev_s[-12:] + nxt_s[:12])) % 11) - 5) / 100.0
    return round(max(0.2, gap + wobble), 3)


def _speech_bounds(pcm: array, sr: int, *, lead: float = 0.035, tail: float = 0.09) -> tuple[int, int]:
    """First/last sample of real speech in a phrase (energy relative to the phrase's own peak)."""
    if not pcm:
        return 0, 0
    hop = max(1, int(sr * 0.010))
    rms: list[float] = []
    for i in range(0, len(pcm), hop):
        seg = pcm[i:i + hop]
        rms.append(math.sqrt(sum(v * v for v in seg) / max(1, len(seg))))
    peak = max(rms) if rms else 0.0
    if peak <= 0:
        return 0, len(pcm)
    thr = max(60.0, peak * 0.0178)  # about -35 dB under the phrase's own peak
    voiced = [i for i, v in enumerate(rms) if v >= thr]
    if not voiced:
        return 0, len(pcm)
    a = max(0, voiced[0] * hop - int(lead * sr))
    b = min(len(pcm), (voiced[-1] + 1) * hop + int(tail * sr))
    return a, b


def _inner_pause_targets(phrase: str, marks: list[dict]) -> list[float]:
    """For each word mark, the pause a person would leave after it (0 when none), from the script's punctuation."""
    targets = [0.0] * len(marks)
    pos = 0
    # Voice engines report the words they actually spoke ("three thousand dollars", not "$3,000").
    low = normalize_tts_text(phrase)
    for i, m in enumerate(marks):
        token = str(m.get('word', '')).strip()
        if not token:
            continue
        found = low.find(token, pos)
        if found < 0:
            core = re.sub(r'^[^\w$]+|[^\w%]+$', '', token)
            found = low.find(core, pos) if core else -1
            token = core
        if found < 0:
            continue
        end = found + len(token)
        pos = end
        tail = low[end:end + 3].lstrip('"\'”’)]}')
        if i < len(marks) - 1 and tail[:1] in _INNER_PAUSE_SEC:
            targets[i] = _INNER_PAUSE_SEC[tail[:1]]
    # A person also breathes inside a long clause, usually just before "and", "but", "so"...
    run_start = 0
    for i in range(len(marks) + 1):
        if i == len(marks) or targets[i] > 0:
            end = min(i, len(marks) - 1)
            if end - run_start + 1 > 11:
                mid = (run_start + end) / 2.0
                options = [
                    k for k in range(run_start + 3, end - 2)
                    if _BREATH_WORD_RE.match(str(marks[k].get('word', '')))
                ]
                if options:
                    k = min(options, key=lambda x: abs(x - mid))
                    targets[k - 1] = max(targets[k - 1], 0.16)
            run_start = i + 1
    return targets


def _synth_human_cadence(
    phrases: list[str],
    out_wav: Path,
    *,
    voice: str,
    rate_for,
    pitch: str,
    work_dir: Path,
    prefix: str,
    lead_pad: float,
    tail_pad: float,
    tempo: float,
    sample_rate: str,
    extra_filters: list[str] | None,
    base_pause: float,
) -> list[dict]:
    """Synthesize sentence by sentence, trim each to its own speech, and join them with human-length pauses.

    The TTS engine's own leading/trailing silence is removed first, so every pause is exactly the one
    chosen here (the old path stacked engine silence on top of fixed gaps: ~0.8 s after every sentence
    and ~1.4 s between "Margin Rule:" and the rule). Where the engine gives word marks, commas, colons
    and dashes get a real breath. Returns word marks relative to the start of ``out_wav`` (seconds), so
    captions and on-screen text follow the actual voice.
    """
    sr_native: int | None = None
    pcm_all = array('h')
    marks_all: list[dict] = []
    for idx, phrase in enumerate(phrases):
        raw = work_dir / f'{prefix}_p{idx:02d}_raw.wav'
        raw_marks = _synth_raw_for_pacing(phrase, voice, rate_for(phrase), pitch, raw)
        with wave.open(str(raw), 'rb') as wf:
            w_sr = max(1, wf.getframerate())
            w_ch = max(1, wf.getnchannels())
            data = array('h', wf.readframes(wf.getnframes()))
        try:
            raw.unlink()
        except OSError:
            pass
        if w_ch > 1:
            data = array('h', (sum(data[j:j + w_ch]) // w_ch for j in range(0, len(data) - w_ch + 1, w_ch)))
        if sr_native is None:
            sr_native = w_sr
        elif w_sr != sr_native:
            ratio = sr_native / float(w_sr)
            n = max(1, int(round(len(data) * ratio)))
            data = array('h', (data[min(len(data) - 1, int(k / ratio))] for k in range(n)))
        sr = sr_native
        if idx == 0:
            pcm_all.extend([0] * int(round(max(0.0, lead_pad) * tempo * sr)))
        a, b = _speech_bounds(data, sr)
        marks = sorted(
            ({'word': str(m.get('word', '')), 'start': float(m['start']), 'end': float(m['end'])} for m in raw_marks),
            key=lambda m: m['start'],
        )
        # Breaths at commas/colons/dashes: widen the natural gap between two words to the target.
        inserts: list[tuple[int, int]] = []
        for i, target in enumerate(_inner_pause_targets(phrase, marks)):
            if target <= 0 or i + 1 >= len(marks):
                continue
            natural = max(0.0, marks[i + 1]['start'] - marks[i]['end'])
            extra = target - natural
            if extra < 0.04:
                continue
            at = int(round(((marks[i]['end'] + marks[i + 1]['start']) / 2.0) * sr))
            if a < at < b:
                inserts.append((at, int(round(extra * sr))))
        base_at = len(pcm_all)
        cursor = a
        shifted: list[tuple[int, int]] = []
        added = 0
        for at, n in inserts:
            pcm_all.extend(data[cursor:at])
            pcm_all.extend([0] * n)
            added += n
            shifted.append((at, added))
            cursor = at
        pcm_all.extend(data[cursor:b])

        def _shift(t: float) -> float:
            sample = int(round(t * sr))
            extra = 0
            for at, total in shifted:
                if sample >= at:
                    extra = total
            return (base_at + (min(max(sample, a), b) - a) + extra) / sr

        for m in marks:
            st = _shift(m['start'])
            en = max(st + 0.01, _shift(m['end']))
            marks_all.append({'word': m['word'], 'start': st, 'end': en})
        if idx < len(phrases) - 1:
            gap = human_pause_after(phrase, phrases[idx + 1], base=base_pause)
            pcm_all.extend([0] * int(round(gap * tempo * sr)))
    sr = sr_native or int(sample_rate)
    pcm_all.extend([0] * int(round(max(0.0, tail_pad) * tempo * sr)))
    combined = work_dir / f'{prefix}_human_raw.wav'
    with wave.open(str(combined), 'wb') as cwf:
        cwf.setnchannels(1)
        cwf.setsampwidth(2)
        cwf.setframerate(sr)
        cwf.writeframes(pcm_all.tobytes())
    trim_and_pace_segment(
        combined, out_wav, [], lead_pad=0.0, tail_pad=0.0, tempo=tempo, sample_rate=sample_rate,
        extra_filters=extra_filters, preserve_natural_pauses=True,
    )
    try:
        combined.unlink()
    except OSError:
        pass
    t = float(tempo) if abs(float(tempo) - 1.0) > 1e-3 else 1.0
    return [
        {'word': m['word'], 'start': round(m['start'] / t, 4), 'end': round(m['end'] / t, 4)}
        for m in marks_all
    ]


def pacing_report(marks: list[dict], total_sec: float, *, header_gap: float | None = None) -> dict:
    """Numbers a person would hear: words per minute, longest stretch without a breath, pause spread."""
    gaps = [max(0.0, marks[i + 1]['start'] - marks[i]['end']) for i in range(len(marks) - 1)] if marks else []
    longest = run_start = 0.0
    if marks:
        run_start = marks[0]['start']
        for i, g in enumerate(gaps):
            if g >= 0.2:
                longest = max(longest, marks[i]['end'] - run_start)
                run_start = marks[i + 1]['start']
        longest = max(longest, marks[-1]['end'] - run_start)
    pauses = [g for g in gaps if g >= 0.2]
    return {
        'words': len(marks),
        'wpm': round(len(marks) / max(1e-6, total_sec) * 60.0, 1),
        'longest_run_sec': round(longest, 2),
        'pauses': len(pauses),
        'pause_min_sec': round(min(pauses), 2) if pauses else 0.0,
        'pause_max_sec': round(max(pauses), 2) if pauses else 0.0,
        'margin_rule_gap_sec': None if header_gap is None else round(header_gap, 2),
    }


def synth_sentence_paced_audio(
    text: str,
    out_wav: Path,
    *,
    voice: str,
    rate: str,
    pitch: str,
    work_dir: Path,
    prefix: str,
    lead_pad: float = 0.04,
    tail_pad: float = 0.10,
    tempo: float = 1.06,
    sample_rate: str = '44100',
    extra_filters: list[str] | None = None,
    inter_sentence_pause_sec: float = 0.360,
    margin_rule_pause_sec: float = 0.440,
    after_margin_rule_pause_sec: float = 0.400,
    story_role: str | None = None,
    vocal_register_contrast: bool = False,
    scene_idx: int | None = None,
    total_scenes: int | None = None,
    human_cadence: bool = False,
) -> tuple[list[dict], float]:
    """Synthesize continuous per-sentence TTS passes and insert exact zero-amplitude PCM breath silences."""
    sentences = split_spoken_sentences(text)
    if not sentences:
        _run_ffmpeg('-f', 'lavfi', '-i', f'anullsrc=r={sample_rate}:cl=mono', '-t', '0.200', str(out_wav))
        return [], 0.0

    def _sentence_rate(sent: str) -> str:
        if not vocal_register_contrast:
            return rate
        low = sent.casefold()
        if low.startswith('margin rule') or any(
            k in low for k in ('$', '%', 'percent', 'equals', 'total', 'behind', 'ahead', 'break-even', 'difference')
        ):
            return adjust_tts_rate(rate, -3)
        if story_role in ('hook', 'escalation', 'setup_and_trap'):
            return adjust_tts_rate(rate, 4)
        return rate

    if human_cadence:
        phrases = split_human_phrases(text)
        marks = _synth_human_cadence(
            phrases, out_wav, voice=voice, rate_for=_sentence_rate, pitch=pitch, work_dir=work_dir,
            prefix=prefix, lead_pad=lead_pad, tail_pad=tail_pad, tempo=tempo, sample_rate=sample_rate,
            extra_filters=extra_filters, base_pause=inter_sentence_pause_sec,
        )
        dur = _ffprobe_duration(out_wav) if out_wav.exists() else 0.0
        idx_label = scene_idx if scene_idx is not None else prefix
        tot_label = total_scenes if total_scenes is not None else '?'
        words = sum(len(p.split()) for p in phrases)
        print(f"[TTS] Scene {idx_label}/{tot_label} ready ({dur:.1f}s, {words} words, {len(phrases)} phrases)", flush=True)
        return marks, 0.0

    if len(sentences) == 1:
        raw_wav = work_dir / f'{prefix}_raw.wav'
        raw_marks = _synth_raw_for_pacing(sentences[0], voice, _sentence_rate(sentences[0]), pitch, raw_wav)
        res_marks, res_trim = trim_and_pace_segment(
            raw_wav,
            out_wav,
            raw_marks,
            lead_pad=lead_pad,
            tail_pad=tail_pad,
            tempo=tempo,
            sample_rate=sample_rate,
            extra_filters=extra_filters,
            preserve_natural_pauses=True,
        )
        if out_wav.exists():
            dur = _ffprobe_duration(out_wav)
            idx_label = scene_idx if scene_idx is not None else prefix
            tot_label = total_scenes if total_scenes is not None else '?'
            print(f"[TTS] Scene {idx_label}/{tot_label} ready ({dur:.1f}s)", flush=True)
        return res_marks, res_trim

    sr_int = int(sample_rate)
    if _synth_tts is _DEFAULT_SYNTH_TTS:
        # Fast single-FFmpeg-per-scene offline path: synth sentences with Piper/espeak in memory/WAV, concat PCM + pauses, run 1 FFmpeg pace pass.
        scene_raw_pcm = array('h')
        native_sr: int | None = None
        for s_idx, sentence in enumerate(sentences):
            is_mr_header = bool(re.fullmatch(r'margin\s+rule:?', sentence.strip(), re.IGNORECASE))
            sent_wav_raw = work_dir / f'{prefix}_s{s_idx:02d}_raw.wav'
            _synth_raw_for_pacing(sentence, voice, _sentence_rate(sentence), pitch, sent_wav_raw)
            with wave.open(str(sent_wav_raw), 'rb') as wf:
                w_sr = max(1, wf.getframerate())
                w_ch = max(1, wf.getnchannels())
                raw_arr = array('h', wf.readframes(wf.getnframes()))
            if sent_wav_raw.exists():
                try:
                    sent_wav_raw.unlink()
                except OSError:
                    pass
            if w_ch > 1:
                raw_arr = array('h', (
                    max(-32768, min(32767, sum(raw_arr[j:j + w_ch]) // w_ch))
                    for j in range(0, len(raw_arr) - w_ch + 1, w_ch)
                ))
            if native_sr is None:
                native_sr = w_sr
            elif w_sr != native_sr:
                # Resample sentence if fallback changed sample rate
                ratio_sr = native_sr / float(w_sr)
                new_n = max(1, int(round(len(raw_arr) * ratio_sr)))
                raw_arr = array('h', (raw_arr[min(len(raw_arr) - 1, int(k / ratio_sr))] for k in range(new_n)))
            scene_raw_pcm.extend(raw_arr)
            if s_idx < len(sentences) - 1:
                next_sent = sentences[s_idx + 1].lstrip()
                if is_mr_header:
                    gap_sec = float(after_margin_rule_pause_sec)
                elif re.match(r'^margin\s+rule\s*:?', next_sent, re.IGNORECASE):
                    gap_sec = float(margin_rule_pause_sec)
                else:
                    gap_sec = float(inter_sentence_pause_sec)
                scene_raw_pcm.extend([0] * max(0, round(gap_sec * tempo * (native_sr or sr_int))))

        combined_raw_wav = work_dir / f'{prefix}_combined_raw.wav'
        with wave.open(str(combined_raw_wav), 'wb') as cwf:
            cwf.setnchannels(1)
            cwf.setsampwidth(2)
            cwf.setframerate(native_sr or sr_int)
            cwf.writeframes(scene_raw_pcm.tobytes())
        trim_and_pace_segment(
            combined_raw_wav,
            out_wav,
            [],
            lead_pad=lead_pad,
            tail_pad=tail_pad,
            tempo=tempo,
            sample_rate=sample_rate,
            extra_filters=extra_filters,
            preserve_natural_pauses=True,
        )
        if combined_raw_wav.exists():
            try:
                combined_raw_wav.unlink()
            except OSError:
                pass
        dur = _ffprobe_duration(out_wav) if out_wav.exists() else (len(scene_raw_pcm) / max(1, native_sr or sr_int))
        idx_label = scene_idx if scene_idx is not None else prefix
        tot_label = total_scenes if total_scenes is not None else '?'
        print(f"[TTS] Scene {idx_label}/{tot_label} ready ({dur:.1f}s)", flush=True)
        return [], 0.0

    combined_pcm = array('h')
    combined_marks: list[dict] = []
    for s_idx, sentence in enumerate(sentences):
        is_mr_header = bool(re.fullmatch(r'margin\s+rule:?', sentence.strip(), re.IGNORECASE))
        sent_wav_raw = work_dir / f'{prefix}_s{s_idx:02d}_raw.wav'
        sent_wav = work_dir / f'{prefix}_s{s_idx:02d}_paced.wav'
        raw_s_marks = _synth_raw_for_pacing(sentence, voice, _sentence_rate(sentence), pitch, sent_wav_raw)
        if is_mr_header and raw_s_marks:
            raw_s_marks = [
                {**m, 'word': (m['word'].rstrip(':') + ':') if re.sub(r'[^\w]', '', m['word'].casefold()) == 'rule' else m['word']}
                for m in raw_s_marks
            ]
        s_lead = lead_pad if s_idx == 0 else 0.010
        s_tail = tail_pad if s_idx == len(sentences) - 1 else 0.015
        adj_s_marks, adj_s_trim = trim_and_pace_segment(
            sent_wav_raw,
            sent_wav,
            raw_s_marks,
            lead_pad=s_lead,
            tail_pad=s_tail,
            tempo=tempo,
            sample_rate=sample_rate,
            extra_filters=extra_filters,
            preserve_natural_pauses=True,
        )
        with wave.open(str(sent_wav), 'rb') as wf:
            sent_pcm = array('h', wf.readframes(wf.getnframes()))
        offset_sec = len(combined_pcm) / sr_int
        for mark in adj_s_marks:
            rel_s = max(0.0, float(mark['start']) - adj_s_trim)
            rel_e = max(rel_s + 0.01, float(mark['end']) - adj_s_trim)
            combined_marks.append({
                **mark,
                'start': round(offset_sec + rel_s, 4),
                'end': round(offset_sec + rel_e, 4),
            })
        combined_pcm.extend(sent_pcm)
        if s_idx < len(sentences) - 1:
            next_sent = sentences[s_idx + 1].lstrip()
            if is_mr_header:
                gap_sec = float(after_margin_rule_pause_sec)
            elif re.match(r'^margin\s+rule\s*:?', next_sent, re.IGNORECASE):
                gap_sec = float(margin_rule_pause_sec)
            else:
                gap_sec = float(inter_sentence_pause_sec)
            silence_samples = max(0, round(gap_sec * sr_int))
            combined_pcm.extend([0] * silence_samples)

    with wave.open(str(out_wav), 'wb') as out_wf:
        out_wf.setnchannels(1)
        out_wf.setsampwidth(2)
        out_wf.setframerate(sr_int)
        out_wf.writeframes(combined_pcm.tobytes())
    dur = len(combined_pcm) / max(1, sr_int)
    idx_label = scene_idx if scene_idx is not None else prefix
    tot_label = total_scenes if total_scenes is not None else '?'
    print(f"[TTS] Scene {idx_label}/{tot_label} ready ({dur:.1f}s)", flush=True)
    return combined_marks, 0.0


def build_timed_audio_and_timeline(
    beats: list[dict],
    theme_cfg: dict,
    work_dir: Path,
    out_aac: Path,
    *,
    tail_breath_sec: float = 0.0,
    loop_settle_sec: float = 0.0,
) -> tuple[float, list[dict]]:
    audio_cfg = theme_cfg['audio']
    voice = audio_cfg['tts_voice']
    rate = audio_cfg.get('tts_rate', '+0%')
    pitch = audio_cfg.get('tts_pitch', '+0Hz')
    sr = str(audio_cfg['sample_rate'])
    seg_files = []
    segment_ends = []
    timed_beats = []
    cursor = 0.0

    for idx, beat in enumerate(beats):
        spoken = beat['spoken_text'].strip()
        pause_after = beat['pause_after_sec']
        outro_cfg_peek = theme_cfg.get('outro') or {}
        is_last_before_margin_rule = (
            bool(outro_cfg_peek)
            and idx == len(beats) - 1
            and 'margin rule' in str(outro_cfg_peek.get('spoken_text', '')).casefold()
        )
        beat_start = cursor
        boundaries = []
        trim_start = 0.0
        voice_start = beat_start
        voice_end = beat_start

        if spoken:
            wav_path = work_dir / f'beat_{idx:02d}_speech.wav'
            segment_rate = audio_cfg.get('hook_rate', rate) if idx == 0 else rate
            lead_pad = 0.08 if idx == 0 else 0.04
            extra_filters: list[str] = []
            if idx == 0:
                extra_filters = [f"volume={audio_cfg.get('hook_gain_db', 1.0)}dB", 'alimiter=limit=0.89:level=0:latency=1']
            tempo = float(audio_cfg.get('pacing_tempo', 1.06))
            inter_sent_sec = float(audio_cfg.get('inter_sentence_pcm_pause_sec', 0.360))
            margin_pause_sec = float(audio_cfg.get('margin_rule_pcm_pause_sec', 0.440))
            after_mr_sec = float(audio_cfg.get('after_margin_rule_pcm_pause_sec', 0.400))
            boundaries, trim_start = synth_sentence_paced_audio(
                spoken,
                wav_path,
                voice=voice,
                rate=segment_rate,
                pitch=pitch,
                work_dir=work_dir,
                prefix=f'beat_{idx:02d}',
                lead_pad=lead_pad,
                tail_pad=0.10,
                tempo=tempo,
                sample_rate=sr,
                extra_filters=extra_filters,
                inter_sentence_pause_sec=inter_sent_sec,
                margin_rule_pause_sec=margin_pause_sec,
                after_margin_rule_pause_sec=after_mr_sec,
                human_cadence=bool(audio_cfg.get('human_cadence', False)),
            )
            if idx == 0 and boundaries:
                max_hook = float(audio_cfg.get('hook_max_sec', 2.0))
                hook_dur = boundaries[-1]['end'] - trim_start
                if hook_dur > max_hook > 0.2 and float(audio_cfg.get('hook_max_speedup', 1.35)) > 1.001:
                    hook_ratio = max(1.0, min(float(audio_cfg.get('hook_max_speedup', 1.35)), hook_dur / max_hook))
                    hook_scaled = work_dir / f'beat_{idx:02d}_hook_scaled.wav'
                    _run_ffmpeg(
                        '-i', str(wav_path), '-af', _atempo_filter_chain(hook_ratio),
                        '-ar', str(sr), '-ac', '1', str(hook_scaled),
                    )
                    hook_scaled.replace(wav_path)
                    trim_start = trim_start / hook_ratio
                    boundaries = [
                        {
                            **m,
                            'start': round(float(m['start']) / hook_ratio, 4),
                            'end': round(float(m['end']) / hook_ratio, 4),
                        }
                        for m in boundaries
                    ]
            duration = _ffprobe_duration(wav_path)
            seg_files.append(wav_path)
            cursor += duration
            voice_start = beat_start + boundaries[0]['start'] - trim_start if boundaries else beat_start
            voice_end = min(cursor, beat_start + boundaries[-1]['end'] - trim_start) if boundaries else cursor

        speech_end = cursor
        if is_last_before_margin_rule and spoken:
            target_margin_pause = float(audio_cfg.get('margin_rule_pcm_pause_sec', 0.440))
            tail_already = max(0.0, cursor - voice_end)
            pause_after = max(0.0, target_margin_pause - tail_already)
        if pause_after > 0:
            silence = work_dir / f'beat_{idx:02d}_pause.wav'
            _run_ffmpeg('-f', 'lavfi', '-i', f'anullsrc=r={sr}:cl=mono', '-t', f'{pause_after:.3f}', str(silence))
            seg_files.append(silence)
            cursor += _ffprobe_duration(silence)

        segment_ends.append(len(seg_files))
        rhythm_beats = [round(beat_start + rb, 3) for rb in detect_rhythm_beats(wav_path)] if spoken else []
        word_timings = [
            {
                'word': str(mark.get('word', '')),
                'start': round(max(beat_start, beat_start + mark['start'] - trim_start), 4),
                'end': round(min(speech_end, beat_start + mark['end'] - trim_start), 4),
            }
            for mark in boundaries
        ]
        timed_beats.append({
            **beat,
            'start': beat_start,
            'voice_start': voice_start,
            'voice_end': voice_end,
            'speech_levels': speech_levels(wav_path, theme_cfg['visuals']['fps']) if spoken else [],
            'rhythm_beats': rhythm_beats,
            'word_timings': word_timings,
            'speech_windows': [
                (w['start'], w['end'])
                for w in word_timings
            ],
            'end': cursor,
            'duration': round(max(0.0, cursor - beat_start), 4),
            'caption_chunks': _caption_chunks(spoken, boundaries, beat_start, trim_start, speech_end,
                                              audio_cfg.get('caption_pause_sec', 0.24)),
        })

    low, high = audio_cfg.get('duration_sec', (40.0, 51.0))
    final_window = audio_cfg.get('final_duration_sec', (45, 55))
    if outro_cfg := theme_cfg.get('outro'):
        outro, outro_start, cursor = _build_outro_audio(
            outro_cfg, audio_cfg, work_dir, cursor, int(theme_cfg['visuals']['fps']),
            tail_breath_sec=tail_breath_sec, loop_settle_sec=loop_settle_sec,
        )
        seg_files.append(outro)
        timed_beats[-1]['end'] = outro_start
        timed_beats[-1]['duration'] = round(max(0.0, outro_start - timed_beats[-1]['start']), 4)
    if final_window and 0 < final_window[0] - cursor <= audio_cfg.get('max_proof_hold_sec', 0):
        # Pad on revelation beats when needed to keep Shorts comfortably inside 45-55s.
        fps = theme_cfg['visuals']['fps']
        holds = [i for i, beat in enumerate(timed_beats) if beat['story_role'] == 'revelation']
        if not holds:
            holds = [i for i, beat in enumerate(timed_beats) if beat['story_role'] in ('revelation', 'payoff')]
        frames = math.ceil((final_window[0] - cursor) * fps)
        shift = 0.
        inserted = 0
        for i, beat in enumerate(timed_beats):
            for key in ('start', 'end', 'voice_start', 'voice_end'):
                beat[key] += shift
            beat['speech_windows'] = [(a + shift, b + shift) for a, b in beat['speech_windows']]
            for wm in beat.get('word_timings') or ():
                wm['start'] += shift
                wm['end'] += shift
            for chunk in beat['caption_chunks']:
                for mark in [chunk, *chunk['words']]:
                    mark['start'] += shift
                    mark['end'] += shift
            if i in holds:
                count = frames // len(holds) + (holds.index(i) < frames % len(holds))
                if count:
                    seconds = count / fps
                    silence = work_dir / f'proof_hold_{i}.wav'
                    _run_ffmpeg('-f', 'lavfi', '-i', f'anullsrc=r={sr}:cl=mono', '-t', f'{seconds:.9f}', str(silence))
                    seg_files.insert(segment_ends[i] + inserted, silence)
                    inserted += 1
                    beat['end'] += seconds
                    shift += seconds
            beat['duration'] = round(max(0.0, beat['end'] - beat['start']), 4)
        cursor = round(cursor + shift, 9)

    # Decode & normalize every segment into uniform 48,000 Hz stereo 16-bit PCM WAV before concatenating.
    norm_segs: list[Path] = []
    for s_idx, seg in enumerate(seg_files):
        is_pause_seg = ('_pause' in seg.stem) or ('proof_hold_' in seg.stem)
        norm_path = work_dir / f'norm_{s_idx:03d}_{seg.stem}.wav'
        normalize_wav_48k_stereo(seg, norm_path, min_bytes=(44 if is_pause_seg else 1024))
        norm_segs.append(norm_path)

    concat_txt = work_dir / 'concat.txt'
    concat_txt.write_text('\n'.join(f"file '{p.name}'" for p in norm_segs) + '\n', encoding='utf-8')

    if final_window:
        target_win = (float(final_window[0]) + 1.0, float(final_window[1]) - 1.0)
    else:
        target_win = (float(low), float(high))
    raw_ratio = 1.0
    if cursor > 0 and (cursor < target_win[0] or cursor > target_win[1]):
        target_edge = target_win[0] if cursor < target_win[0] else target_win[1]
        raw_ratio = cursor / max(1.0, target_edge)
    # Nudge speed only within a natural range so the voice never sounds slowed or rushed;
    # a Short that is naturally shorter stays shorter instead of being stretched.
    ratio = max(SHORT_ATEMPO_MIN, min(SHORT_ATEMPO_MAX, raw_ratio))
    if cursor > 0 and abs(ratio - 1.0) >= 0.005:
        if abs(raw_ratio - ratio) > 1e-6:
            print(f'[TTS] Wanted atempo {raw_ratio:.3f}, applying {ratio:.3f} to keep a natural voice.', flush=True)
        master_raw = work_dir / 'master_voice_48k.wav'
        master_scaled = work_dir / 'master_voice_scaled_48k.wav'
        _run_ffmpeg('-f', 'concat', '-safe', '0', '-i', str(concat_txt), '-c:a', 'pcm_s16le', str(master_raw))
        _run_ffmpeg(
            '-i', str(master_raw),
            '-af', _atempo_filter_chain(ratio),
            '-ar', '48000', '-ac', '2', '-sample_fmt', 's16', '-c:a', 'pcm_s16le',
            str(master_scaled),
        )
        new_cursor = _ffprobe_duration(master_scaled)
        scale_t = new_cursor / max(1e-6, cursor)
        print(
            f'[TTS] Master atempo pass: {cursor:.2f}s -> {new_cursor:.2f}s (atempo={ratio:.3f}).',
            flush=True,
        )
        for beat in timed_beats:
            for key in ('start', 'end', 'voice_start', 'voice_end'):
                beat[key] = round(float(beat[key]) * scale_t, 6)
            beat['duration'] = round(max(0.0, beat['end'] - beat['start']), 4)
            beat['rhythm_beats'] = [round(float(rb) * scale_t, 3) for rb in beat.get('rhythm_beats') or ()]
            beat['speech_windows'] = [(round(a * scale_t, 4), round(b * scale_t, 4)) for a, b in (beat.get('speech_windows') or ())]
            for wm in beat.get('word_timings') or ():
                wm['start'] = round(float(wm['start']) * scale_t, 4)
                wm['end'] = round(float(wm['end']) * scale_t, 4)
            for chunk in beat.get('caption_chunks') or ():
                for mark in [chunk, *(chunk.get('words') or ())]:
                    mark['start'] = round(float(mark['start']) * scale_t, 4)
                    mark['end'] = round(float(mark['end']) * scale_t, 4)
        if theme_cfg.get('outro') and (work_dir / 'outro_marks.json').exists():
            try:
                om = json.loads((work_dir / 'outro_marks.json').read_text(encoding='utf-8'))
                for m in om:
                    m['start'] = round(float(m['start']) * scale_t, 4)
                    m['end'] = round(float(m['end']) * scale_t, 4)
                (work_dir / 'outro_marks.json').write_text(json.dumps(om), encoding='utf-8')
            except (OSError, json.JSONDecodeError, TypeError, ValueError):
                pass
        cursor = new_cursor
        concat_txt.write_text(f"file '{master_scaled.name}'\n", encoding='utf-8')

    all_rhythm_beats = sorted(rb for b in timed_beats for rb in b.get('rhythm_beats', []))
    swell_windows: list[tuple[float, float]] = []
    for b in timed_beats:
        wt_list = b.get('word_timings') or []
        for wi in range(len(wt_list) - 1):
            g0, g1 = float(wt_list[wi]['end']), float(wt_list[wi + 1]['start'])
            if g1 - g0 >= 0.25:
                swell_windows.append((round(g0, 3), round(g1, 3)))
        if b.get('end', 0.0) - b.get('voice_end', 0.0) >= 0.25:
            swell_windows.append((round(float(b['voice_end']), 3), round(float(b['end']), 3)))
    mix_soundtrack(
        concat_txt, out_aac, sr, timed_beats, cursor, False,
        rhythm_beats=all_rhythm_beats,
        rhythmic_bed_db=-32.0,
        swell_windows=None,
        procedural_bed=False,
    )
    # Clean up intermediate beat WAVs/MP3s after mixing to save runner disk space (keep outro.wav for QA checks).
    for tmp_p in (
        *norm_segs,
        *work_dir.glob('beat_*_speech.wav'),
        *work_dir.glob('beat_*_pause.wav'),
        *work_dir.glob('beat_*_raw.wav'),
        *work_dir.glob('beat_*_raw.mp3'),
        *work_dir.glob('beat_*_paced.wav'),
        *work_dir.glob('proof_hold_*.wav'),
        work_dir / 'master_voice_48k.wav',
        work_dir / 'master_voice_scaled_48k.wav',
    ):
        if tmp_p.exists():
            try:
                tmp_p.unlink()
            except OSError:
                pass
    try:
        all_marks = [dict(m) for b in timed_beats for m in (b.get('word_timings') or [])]
        header_gap = None
        marks_path = work_dir / 'outro_marks.json'
        if theme_cfg.get('outro') and marks_path.exists():
            o_start = float(timed_beats[-1]['end'])
            o_marks = [
                {'word': m['word'], 'start': o_start + float(m['start']), 'end': o_start + float(m['end'])}
                for m in json.loads(marks_path.read_text(encoding='utf-8'))
            ]
            norm = [re.sub(r'[^\w]', '', str(m['word']).casefold()) for m in o_marks]
            for i in range(len(norm) - 2):
                if norm[i] == 'margin' and norm[i + 1] == 'rule':
                    header_gap = o_marks[i + 2]['start'] - o_marks[i + 1]['end']
                    break
            all_marks.extend(o_marks)
        report = pacing_report(sorted(all_marks, key=lambda m: m['start']), cursor, header_gap=header_gap)
        (work_dir / 'pacing_report.json').write_text(json.dumps(report), encoding='utf-8')
        print(f'[Pacing] {json.dumps(report)}', flush=True)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f'[Pacing] report skipped: {exc}', flush=True)
    return cursor, timed_beats
