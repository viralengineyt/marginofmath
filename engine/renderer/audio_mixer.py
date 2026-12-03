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
    """Measure the dry voice before adding ambience or foley."""
    with wave.open(str(wav_path), 'rb') as source:
        samples = array('h', source.readframes(source.getnframes()))
        rate = source.getframerate()
    levels = []
    for frame in range(math.ceil(len(samples) * fps / rate)):
        chunk = samples[round(frame * rate / fps):round((frame + 1) * rate / fps)]
        rms = math.sqrt(sum(x*x for x in chunk) / max(1, len(chunk)))
        levels.append(min(1., max(0., (rms - 90) / 2850)) ** .7)
    return levels


def mix_soundtrack(concat_txt, out_aac, sr, beats, duration, sound_design):
    inputs = ['-f', 'concat', '-safe', '0', '-i', str(concat_txt)]
    if sound_design:
        # Band-limited room tone; each prop sound has a short physical decay.
        inputs += ['-f', 'lavfi', '-i', f'anoisesrc=color=pink:a=0.005:d={duration}:seed=17']
        chain = ['[1:a]lowpass=f=680[room]']
        tracks = ['[0:a]', '[room]']
        cues = {'escalation': 'anoisesrc=color=white:a=0.028:d=0.15:seed=21,highpass=f=2400',
                'pause': 'sine=f=170:d=0.10,volume=0.32',
                'revelation': 'sine=f=710:d=0.085,volume=0.20'}
        for i, beat in enumerate(beats):
            tone = cues.get(beat['story_role'])
            if tone:
                at = round(beat['start'] * 1000)
                chain.append(f'{tone},afade=t=in:d=0.008,afade=t=out:st=0.016:d=0.065,adelay={at}[cue{i}]')
                tracks.append(f'[cue{i}]')
        chain.append(''.join(tracks) + f'amix=inputs={len(tracks)}:duration=first:normalize=0,alimiter=limit=0.95:level=0:latency=1[mix]')
        inputs += ['-filter_complex', ';'.join(chain), '-map', '[mix]']
    _run_ffmpeg(*inputs, '-c:a', 'aac', '-b:a', '192k', '-ar', sr, '-ac', '2', str(out_aac))


def _build_outro_audio(cfg, audio_cfg, work_dir, body_duration, fps):
    card_sec = float(cfg.get('min_duration_sec', 3.4))
    if not 0 < cfg['transition_sec'] <= card_sec:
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
    first_word, last_word = marks[0]['start'], marks[-1]['end']
    hold_sec = max(card_sec, last_word - first_word + 0.24)
    outro_frames = math.ceil(hold_sec * fps - 1e-8)
    outro_sec = outro_frames / fps
    if outro_sec > cfg['max_duration_sec']:
        raise ValueError('Outro narration is too long for the configured outro maximum.')

    # The crossfade starts on a frame boundary. Add at most one frame of silence
    # before the CTA, then start the first word on that same boundary.
    outro_start = math.ceil(body_duration * fps - 1e-8) / fps
    sr = int(audio_cfg['sample_rate'])
    pad_samples = max(0, round((outro_start - body_duration) * sr))
    outro = work_dir / 'outro.wav'
    filters = (
        f'atrim=start={first_word:.6f}:end={last_word + 0.10:.6f},asetpts=PTS-STARTPTS,'
        f'aresample={sr},adelay={pad_samples}S:all=1,'
        f'apad=whole_len={pad_samples + round(outro_sec * sr)}'
    )
    _run_ffmpeg('-i', str(raw), '-af', filters, '-ar', str(sr), '-ac', '1', str(outro))
    rel_marks = [
        {'word': m['word'], 'start': round(m['start'] - first_word, 4), 'end': round(m['end'] - first_word, 4)}
        for m in marks
    ]
    (work_dir / 'outro_marks.json').write_text(json.dumps(rel_marks), encoding='utf-8')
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
        beat_start = cursor
        boundaries = []
        trim_start = 0.0
        voice_start = beat_start
        voice_end = beat_start

        if spoken:
            raw_mp3 = work_dir / f'beat_{idx:02d}_raw.mp3'
            wav_path = work_dir / f'beat_{idx:02d}_speech.wav'
            segment_rate = audio_cfg.get('hook_rate', rate) if idx == 0 else rate
            boundaries = asyncio.run(_synth_tts(spoken, voice, segment_rate, pitch, raw_mp3))
            if not boundaries:
                raise PacingError('The speech provider returned no word timings; retry narration.')
            trim_start = max(0.0, boundaries[0]['start'] - 0.04)
            trim_end = boundaries[-1]['end'] + 0.12
            filters = [f'atrim=start={trim_start:.6f}:end={trim_end:.6f}', 'asetpts=PTS-STARTPTS']
            if idx == 0:
                max_hook = audio_cfg.get('hook_max_sec', 2.0)
                if boundaries[-1]['end'] - trim_start > max_hook:
                    raise PacingError(f'Hook exceeds {max_hook:.1f}s in speech. Use fewer syllables and spell out numbers.')
                filters.extend([f"volume={audio_cfg.get('hook_gain_db', 1.0)}dB", 'alimiter=limit=0.89:level=0:latency=1'])
            _run_ffmpeg('-i', str(raw_mp3), '-af', ','.join(filters), '-ar', sr, '-ac', '1', str(wav_path))
            duration = _ffprobe_duration(wav_path)
            seg_files.append(wav_path)
            cursor += duration
            voice_start = beat_start + boundaries[0]['start'] - trim_start
            voice_end = min(cursor, beat_start + boundaries[-1]['end'] - trim_start)

        speech_end = cursor
        if pause_after > 0:
            silence = work_dir / f'beat_{idx:02d}_pause.wav'
            _run_ffmpeg('-f', 'lavfi', '-i', f'anullsrc=r={sr}:cl=mono', '-t', f'{pause_after:.3f}', str(silence))
            seg_files.append(silence)
            cursor += _ffprobe_duration(silence)

        segment_ends.append(len(seg_files))
        timed_beats.append({
            **beat,
            'start': beat_start,
            'voice_start': voice_start,
            'voice_end': voice_end,
            'speech_levels': speech_levels(wav_path, theme_cfg['visuals']['fps']) if spoken else [],
            'speech_windows': [
                (max(beat_start, beat_start + mark['start'] - trim_start),
                 min(speech_end, beat_start + mark['end'] - trim_start))
                for mark in boundaries
            ],
            'end': cursor,
            'caption_chunks': _caption_chunks(spoken, boundaries, beat_start, trim_start, speech_end,
                                              audio_cfg.get('caption_pause_sec', 0.24)),
        })

    low, high = audio_cfg.get('duration_sec', (20, 59))
    final_window = audio_cfg.get('final_duration_sec')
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
        # Keep the hook, speech rate, and trial pauses intact. Let the proof
        # and payoff stay on screen a little longer, before the CTA crossfade.
        fps = theme_cfg['visuals']['fps']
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
    mix_soundtrack(concat_txt, out_aac, sr, timed_beats, cursor, audio_cfg.get('sound_design'))
    return cursor, timed_beats
