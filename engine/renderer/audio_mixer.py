import asyncio
from array import array
import json
import math
import wave
from pathlib import Path
import re
import subprocess

from aiohttp import ClientConnectionError
import edge_tts

from engine.renderer.design_tokens import ffmpeg_bin, probe_media


class PacingError(ValueError):
    """Rendered speech needs a shorter or longer script."""


class ShortRuntime(PacingError):
    def __init__(self, message, rate_factor):
        super().__init__(message)
        self.rate_factor = rate_factor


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


async def _synth_tts(text: str, voice: str, rate: str, pitch: str, out_mp3: Path) -> list[dict]:
    retryable = (ClientConnectionError, TimeoutError, edge_tts.exceptions.NoAudioReceived)
    retryable += tuple(
        error for name in ('ConnectionClosedBeforeAudio', 'IncompleteAudio')
        if (error := getattr(edge_tts.exceptions, name, None)) is not None
    )
    for attempt in range(3):
        comm = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch, boundary='WordBoundary')
        boundaries = []
        try:
            with out_mp3.open('wb') as out:
                async for msg in comm.stream():
                    if msg['type'] == 'audio':
                        out.write(msg['data'])
                    elif msg['type'] == 'WordBoundary':
                        start = msg['offset'] / 10_000_000
                        boundaries.append({
                            'word': msg['text'],
                            'start': start,
                            'end': start + msg['duration'] / 10_000_000,
                        })
        except retryable as exc:
            if attempt == 2:
                raise
            print(f'Voice connection interrupted ({type(exc).__name__}); retrying the same segment.', flush=True)
            await asyncio.sleep(2 ** (attempt + 1))
        else:
            return boundaries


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

    chunks = []
    group = []
    for index, mark in enumerate(marks):
        group.append(mark)
        next_mark = marks[index + 1] if index + 1 < len(marks) else None
        sentence_end = mark['word'].rstrip('”’"\')]}').endswith(('.', '?', '!', '…'))
        gap = next_mark is None or next_mark['start'] - mark['end'] >= pause_sec
        if not (gap or sentence_end or len(group) == 3):
            continue
        limit = min(speech_end, next_mark['start']) if next_mark else speech_end
        end = min(limit, mark['end'] + 0.09) if gap or sentence_end else limit
        # Avoid single-word flicker by rebalancing (3, 1) -> (2, 2) or merging (2, 1) -> (3) within a phrase.
        if len(group) == 1 and chunks:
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
        samples = array('h', source.readframes(source.getnframes()))
        rate = source.getframerate()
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


_SENTENCE_END_CHARS = ('.', '?', '!', '…')
_CLAUSE_END_CHARS = (',', ';', '—', '–', ':')
_REVEAL_LEAD_WORDS = frozenset({
    'is', 'was', 'are', 'at', 'to', 'by', 'of', 'equals', 'totals', 'hits',
    'costs', 'adds', 'saves', 'burns', 'drops', 'jumps', 'lands', 'reaches',
    'becomes', 'charges', 'paying', 'about', 'roughly', 'nearly', 'over', 'under',
})
_NUMBER_TOKEN_RE = re.compile(
    r'^(?:[$£€]?\d+(?:[.,]\d+)?%?'
    r'|zero|one|two|three|four|five|six|seven|eight|nine|ten'
    r'|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen'
    r'|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million)$',
    re.IGNORECASE,
)
_UNIT_OR_REVEAL_NEXT_RE = re.compile(
    r'^(?:dollars?|pounds?|euros?|percent|cents?|pence|bucks?|hundred|thousand|million|yr|year|years|mo|month|months)$',
    re.IGNORECASE,
)


def _align_tokens_with_punctuation(spoken_text: str, boundaries: list[dict]) -> list[str]:
    """Attach source-text clause/sentence punctuation onto WordBoundary tokens even if TTS splits hyphenated/currency words."""
    if not boundaries:
        return []
    b_words = [str(m.get('word', '')) for m in boundaries]
    if not spoken_text:
        return b_words
    src_words = re.sub(r'([—–])', r'\1 ', spoken_text).split()
    norm = lambda s: re.sub(r'[^\w]', '', (s or '').casefold())
    if [norm(w) for w in src_words] == [norm(w) for w in b_words]:
        return src_words

    out = list(b_words)
    s_idx = 0
    rem = norm(src_words[0]) if src_words else ''

    def _trailing_punct(word: str) -> str:
        stripped = word.rstrip('”’"\')]}')
        m = re.search(r'[.,?!;:\u2014\u2013\u2026]+$', stripped)
        return m.group(0) if m else ''

    punct = _trailing_punct(src_words[0]) if src_words else ''
    for b_idx, b_word in enumerate(b_words):
        b_norm = norm(b_word)
        if not b_norm or s_idx >= len(src_words):
            continue
        if rem and rem.startswith(b_norm):
            rem = rem[len(b_norm):]
            if not rem:
                if punct and not b_word.rstrip('”’"\')]}').endswith(tuple(_SENTENCE_END_CHARS + _CLAUSE_END_CHARS)):
                    out[b_idx] = b_word + punct
                s_idx += 1
                if s_idx < len(src_words):
                    rem = norm(src_words[s_idx])
                    punct = _trailing_punct(src_words[s_idx])
                else:
                    rem, punct = '', ''
            continue
        # Currency/number expansion (e.g., "$2.50," -> "two", "dollars", "fifty"):
        # sync on the next source word and attach the prior source word's punctuation to the last numeric token.
        if s_idx + 1 < len(src_words):
            nxt_norm = norm(src_words[s_idx + 1])
            if nxt_norm and nxt_norm.startswith(b_norm):
                if punct and b_idx > 0 and not out[b_idx - 1].rstrip('”’"\')]}').endswith(tuple(_SENTENCE_END_CHARS + _CLAUSE_END_CHARS)):
                    out[b_idx - 1] = out[b_idx - 1] + punct
                s_idx += 1
                rem = nxt_norm[len(b_norm):]
                punct = _trailing_punct(src_words[s_idx])
                if not rem:
                    if punct and not b_word.rstrip('”’"\')]}').endswith(tuple(_SENTENCE_END_CHARS + _CLAUSE_END_CHARS)):
                        out[b_idx] = b_word + punct
                    s_idx += 1
                    if s_idx < len(src_words):
                        rem = norm(src_words[s_idx])
                        punct = _trailing_punct(src_words[s_idx])
                    else:
                        rem, punct = '', ''
    return out


def _is_reveal_number_boundary(tokens: list[str], idx: int, last_pause_idx: int) -> bool:
    """Return True right before a shocking currency/percent/magnitude reveal (spaced >= 2 words from prior pause)."""
    if idx - last_pause_idx < 2 or idx + 1 >= len(tokens):
        return False
    cur_raw = tokens[idx].rstrip('”’"\')]}')
    cur = re.sub(r'[^\w]', '', cur_raw.casefold())
    if cur not in _REVEAL_LEAD_WORDS:
        return False
    nxt_raw = tokens[idx + 1].strip('“‘"\'([{}')
    nxt = re.sub(r'[^\w]', '', nxt_raw.casefold())
    if not (_NUMBER_TOKEN_RE.match(nxt) or re.match(r'^[$£€]\d', nxt_raw) or nxt_raw.endswith('%')):
        return False
    if re.match(r'^[$£€]\d', nxt_raw) or nxt_raw.endswith('%'):
        return True
    lookahead = [re.sub(r'[^\w]', '', t.casefold()) for t in tokens[idx + 1:idx + 5]]
    return any(_UNIT_OR_REVEAL_NEXT_RE.match(t) for t in lookahead)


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
    spoken_text: str = '',
    clause_pauses: bool = False,
    comma_pause_sec: float = 0.28,
    sentence_pause_sec: float = 0.41,
    reveal_pause_sec: float = 0.40,
    landing_pause_before_last_sentence_sec: float | None = None,
) -> tuple[list[dict], float]:
    """Pace speech with natural clause/sentence/reveal breath pauses (or tight clamping when clause_pauses=False)."""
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

    breath = max(0.08, min(0.14, float(max_breath_sec)))
    eff_tempo = max(1.0, min(1.08, float(tempo))) if float(tempo) > 1.0 else 1.0
    trim_start = max(0.0, float(boundaries[0]['start']) - lead_pad)
    last_end = float(boundaries[-1]['end']) + tail_pad

    tokens = _align_tokens_with_punctuation(spoken_text, boundaries) if clause_pauses else [
        str(m.get('word', '')) for m in boundaries
    ]
    last_sent_idx = -1
    if clause_pauses and landing_pause_before_last_sentence_sec is not None:
        for t_i in range(len(tokens) - 2, -1, -1):
            if tokens[t_i].rstrip('”’"\')]}').endswith(_SENTENCE_END_CHARS):
                last_sent_idx = t_i
                break

    # Build kept audio spans, clamping normal inter-word breaths or injecting calibrated clause/sentence/reveal pauses.
    spans: list[tuple[float, float, float]] = []  # (start_sec, end_sec, pad_after_sec)
    shifts: list[float] = [0.0]
    seg_start = trim_start
    cum_removed = 0.0
    last_pause_idx = -10
    for idx in range(len(boundaries) - 1):
        cur_end = float(boundaries[idx]['end'])
        nxt_start = float(boundaries[idx + 1]['start'])
        gap = max(0.0, nxt_start - cur_end)

        target_post: float | None = None
        if clause_pauses:
            tok_stripped = tokens[idx].rstrip('”’"\')]}')
            if idx == last_sent_idx and landing_pause_before_last_sentence_sec is not None:
                target_post = max(0.45, min(0.55, float(landing_pause_before_last_sentence_sec)))
            elif tok_stripped.endswith(_SENTENCE_END_CHARS):
                target_post = max(0.36, min(0.46, float(sentence_pause_sec)))
            elif tok_stripped.endswith(_CLAUSE_END_CHARS):
                target_post = max(0.24, min(0.32, float(comma_pause_sec)))
            elif _is_reveal_number_boundary(tokens, idx, last_pause_idx):
                target_post = max(0.36, min(0.46, float(reveal_pause_sec)))

        if target_post is not None:
            last_pause_idx = idx
            target_pre = target_post * eff_tempo
            if gap > target_pre + 0.01:
                keep_pre = cur_end + target_pre * 0.5
                resume_at = nxt_start - target_pre * 0.5
                if keep_pre > seg_start + 0.005 and resume_at > keep_pre + 0.005:
                    spans.append((seg_start, keep_pre, 0.0))
                    cum_removed += resume_at - keep_pre
                    seg_start = resume_at
            elif gap < target_pre - 0.01:
                insert_pre = target_pre - gap
                split_pt = cur_end + gap * 0.5
                if split_pt > seg_start + 0.005 and split_pt < last_end - 0.005:
                    spans.append((seg_start, split_pt, insert_pre))
                    cum_removed -= insert_pre
                    seg_start = split_pt
        else:
            # Note: gaps measured pre-tempo; aim for post-tempo gap within 0.08-0.14s.
            max_pre_gap = 0.14 * eff_tempo
            if gap > max_pre_gap:
                target_pre = breath * eff_tempo
                keep_pre = cur_end + target_pre * 0.5
                resume_at = nxt_start - target_pre * 0.5
                if resume_at > keep_pre + 0.01:
                    spans.append((seg_start, keep_pre, 0.0))
                    cum_removed += resume_at - keep_pre
                    seg_start = resume_at
        shifts.append(cum_removed)
    spans.append((seg_start, last_end, 0.0))

    chain: list[str] = []
    concat_refs: list[str] = []
    for s_idx, (sp_a, sp_b, pad_dur) in enumerate(spans):
        pad_flt = f',apad=pad_dur={pad_dur:.6f}' if pad_dur > 0.001 else ''
        chain.append(f'[0:a]atrim=start={sp_a:.6f}:end={sp_b:.6f},asetpts=PTS-STARTPTS{pad_flt}[s{s_idx}]')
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


def mix_soundtrack(concat_txt, out_aac, sr, beats, duration, sound_design, rhythm_beats=None, rhythmic_bed_db: float = -28.0):
    inputs = ['-f', 'concat', '-safe', '0', '-i', str(concat_txt)]
    if sound_design:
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


def _build_outro_audio(cfg, audio_cfg, work_dir, body_duration, fps):
    max_dur = float(cfg.get('max_duration_sec', 7.0))
    if not 0 < cfg['transition_sec'] <= max_dur:
        raise ValueError('Outro transition must fit inside the outro duration.')

    raw = work_dir / 'outro_raw.mp3'
    spoken = cfg['spoken_text'].strip()
    if not spoken:
        raise ValueError('Outro narration text is empty.')
    marks = asyncio.run(_synth_tts(
        spoken, audio_cfg['tts_voice'], audio_cfg.get('hook_rate', audio_cfg.get('tts_rate', '+0%')),
        audio_cfg.get('tts_pitch', '+0Hz'), raw,
    ))
    if not marks:
        raise PacingError('The speech provider returned no timings for the outro.')
    tempo = float(audio_cfg.get('pacing_tempo', 1.06))
    breath = float(audio_cfg.get('inter_sentence_breath_sec', 0.11))
    paced_wav = work_dir / 'outro_paced.wav'
    adj_marks, first_word = trim_and_pace_segment(
        raw,
        paced_wav,
        marks,
        lead_pad=0.0,
        tail_pad=0.05,
        max_breath_sec=breath,
        tempo=tempo,
        sample_rate=str(audio_cfg['sample_rate']),
        spoken_text=spoken,
        clause_pauses=True,
    )
    wav_dur = _ffprobe_duration(paced_wav)
    raw_tail = measure_trailing_silence_sec(paced_wav, threshold_db=-40.0)
    last_word = max(0.15, adj_marks[-1]['end'] - first_word)
    sound_end = max(0.15, wav_dur - raw_tail) if wav_dur > raw_tail + 0.05 else last_word
    # Trim trailing silence strictly under 80 ms (target ~45 ms, quantized to video frame).
    target_end = sound_end + 0.045
    min_card = float(cfg.get('min_duration_sec', 0.0))
    if min_card > 0.0:
        target_end = max(min_card, target_end)
    outro_frames = max(1, round(target_end * fps))
    outro_sec = outro_frames / fps
    if outro_sec > max_dur:
        raise ValueError('Outro narration is too long for the configured outro maximum.')

    # The crossfade starts on a frame boundary. Add at most one frame of silence
    # before the outro, then trim/pad tail under 80 ms for a seamless loop into Beat 1.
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
    rel_marks = [
        {'word': m['word'], 'start': round(m['start'] - first_word, 4), 'end': round(m['end'] - first_word, 4)}
        for m in adj_marks
    ]
    (work_dir / 'outro_marks.json').write_text(json.dumps(rel_marks), encoding='utf-8')
    outro_levels = [round(v, 3) for v in speech_levels(outro, fps)]
    (work_dir / 'outro_levels.json').write_text(json.dumps(outro_levels), encoding='utf-8')
    tail_ms = round(measure_trailing_silence_sec(outro, threshold_db=-38.0) * 1000.0, 1)
    (work_dir / 'outro_tail_silence_ms.json').write_text(
        json.dumps({'trailing_silence_ms': tail_ms}),
        encoding='utf-8',
    )
    return outro, outro_start, outro_start + outro_sec


def build_timed_audio_and_timeline(beats: list[dict], theme_cfg: dict, work_dir: Path, out_aac: Path) -> tuple[float, list[dict]]:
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
        is_last_before_outro = bool(theme_cfg.get('outro')) and idx == len(beats) - 1
        beat_start = cursor
        boundaries = []
        trim_start = 0.0
        voice_start = beat_start
        voice_end = beat_start

        if spoken:
            raw_mp3 = work_dir / f'beat_{idx:02d}_raw.mp3'
            wav_path = work_dir / f'beat_{idx:02d}_speech.wav'
            segment_rate = audio_cfg.get('hook_rate', rate) if idx == 0 else rate
            raw_boundaries = asyncio.run(_synth_tts(spoken, voice, segment_rate, pitch, raw_mp3))
            if not raw_boundaries:
                raise PacingError('The speech provider returned no word timings; retry narration.')
            lead_pad = 0.015 if idx == 0 else 0.04
            extra_filters: list[str] = []
            if idx == 0:
                extra_filters = [f"volume={audio_cfg.get('hook_gain_db', 1.0)}dB", 'alimiter=limit=0.89:level=0:latency=1']
            tempo = float(audio_cfg.get('pacing_tempo', 1.06))
            breath = float(audio_cfg.get('inter_sentence_breath_sec', 0.11))
            boundaries, trim_start = trim_and_pace_segment(
                raw_mp3,
                wav_path,
                raw_boundaries,
                lead_pad=lead_pad,
                tail_pad=0.10,
                max_breath_sec=breath,
                tempo=tempo,
                sample_rate=sr,
                extra_filters=extra_filters,
                spoken_text=spoken,
                clause_pauses=(idx > 0),
                comma_pause_sec=float(audio_cfg.get('comma_pause_sec', 0.28)),
                sentence_pause_sec=float(audio_cfg.get('sentence_pause_sec', 0.41)),
                reveal_pause_sec=float(audio_cfg.get('reveal_pause_sec', 0.40)),
            )
            if idx == 0:
                max_hook = audio_cfg.get('hook_max_sec', 2.0)
                if boundaries[-1]['end'] - trim_start > max_hook:
                    raise PacingError(f'Hook exceeds {max_hook:.1f}s in speech. Use fewer syllables and spell out numbers.')
            duration = _ffprobe_duration(wav_path)
            seg_files.append(wav_path)
            cursor += duration
            voice_start = beat_start + boundaries[0]['start'] - trim_start
            voice_end = min(cursor, beat_start + boundaries[-1]['end'] - trim_start)

        speech_end = cursor
        if is_last_before_outro and spoken:
            # Ensure a 450-550ms landing pause right before the final Margin Rule outro line.
            target_landing = max(0.45, min(0.55, float(audio_cfg.get('margin_rule_landing_pause_sec', 0.50))))
            tail_already = max(0.0, cursor - voice_end)
            pause_after = max(0.0, target_landing - tail_already)
        if pause_after > 0:
            silence = work_dir / f'beat_{idx:02d}_pause.wav'
            _run_ffmpeg('-f', 'lavfi', '-i', f'anullsrc=r={sr}:cl=mono', '-t', f'{pause_after:.3f}', str(silence))
            seg_files.append(silence)
            cursor += _ffprobe_duration(silence)

        segment_ends.append(len(seg_files))
        rhythm_beats = [round(beat_start + rb, 3) for rb in detect_rhythm_beats(wav_path)] if spoken else []
        timed_beats.append({
            **beat,
            'start': beat_start,
            'voice_start': voice_start,
            'voice_end': voice_end,
            'speech_levels': speech_levels(wav_path, theme_cfg['visuals']['fps']) if spoken else [],
            'rhythm_beats': rhythm_beats,
            'speech_windows': [
                (max(beat_start, beat_start + mark['start'] - trim_start),
                 min(speech_end, beat_start + mark['end'] - trim_start))
                for mark in boundaries
            ],
            'end': cursor,
            'caption_chunks': _caption_chunks(spoken, boundaries, beat_start, trim_start, speech_end,
                                              audio_cfg.get('caption_pause_sec', 0.24)),
        })

    low, high = audio_cfg.get('duration_sec', (40.0, 51.0))
    final_window = audio_cfg.get('final_duration_sec', (45, 55))
    if not final_window and not low <= cursor <= high:
        change = 'add a short, concrete example line' if cursor < low else 'cut setup and compress the explanation'
        raise PacingError(f'Synthesized runtime is {cursor:.1f}s (allowed {low}–{high}s); {change}.')
    if outro_cfg := theme_cfg.get('outro'):
        outro, outro_start, cursor = _build_outro_audio(
            outro_cfg, audio_cfg, work_dir, cursor, int(theme_cfg['visuals']['fps']),
        )
        seg_files.append(outro)
        timed_beats[-1]['end'] = outro_start
    if final_window and 0 < final_window[0] - cursor <= audio_cfg.get('max_proof_hold_sec', 0):
        # Keep the hook, speech rate, trial pauses, and 450-550ms Margin Rule landing pause intact.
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
        cursor = round(cursor + shift, 9)
    if final_window and not final_window[0] <= cursor <= final_window[1]:
        change = 'expand the concrete setup' if cursor < final_window[0] else 'shorten the setup'
        speech = sum(b['voice_end'] - b['voice_start'] for b in timed_beats[1:])
        if cursor < final_window[0]:
            factor = speech / max(.1, speech + final_window[0] - cursor + .3)
            raise ShortRuntime(f'Runtime {cursor:.1f}s; {change}.', factor)
        if cursor <= final_window[1] + 5.0 and speech > 1.0:
            factor = speech / max(.1, speech - (cursor - final_window[1] + 0.35))
            raise ShortRuntime(f'Runtime {cursor:.1f}s exceeds {final_window[1]}s; {change}.', factor)
        raise PacingError(f'Including outro the runtime is {cursor:.1f}s. Target {final_window}; {change}.')
    concat_txt = work_dir / 'concat.txt'
    concat_txt.write_text('\n'.join(f"file '{p.name}'" for p in seg_files) + '\n', encoding='utf-8')
    all_rhythm_beats = sorted(rb for b in timed_beats for rb in b.get('rhythm_beats', []))
    mix_soundtrack(concat_txt, out_aac, sr, timed_beats, cursor, audio_cfg.get('sound_design'),
                   rhythm_beats=all_rhythm_beats, rhythmic_bed_db=float(audio_cfg.get('rhythmic_bed_db', -28.0)))
    return cursor, timed_beats
