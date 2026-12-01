import asyncio
import math
from pathlib import Path
import re
import subprocess

from aiohttp import ClientConnectionError
import edge_tts


class PacingError(ValueError):
    """Rendered speech needs a shorter or longer script."""


def _ffprobe_duration(media_path: Path) -> float:
    return float(subprocess.check_output(
        ['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
         '-of', 'default=noprint_wrappers=1:nokey=1', str(media_path)],
        text=True,
    ).strip())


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
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', *args], check=True)


def _build_outro_audio(cfg, audio_cfg, work_dir, body_duration, fps):
    card = Path(cfg['video_path'])
    if not card.is_file():
        raise FileNotFoundError(f'Outro video is missing: {card}')
    card_sec = _ffprobe_duration(card)
    if not 0 < cfg['transition_sec'] <= card_sec:
        raise ValueError('Outro transition must fit inside the source video.')
    if card_sec > cfg['max_duration_sec']:
        raise ValueError('Outro video exceeds its configured maximum duration.')

    raw = work_dir / 'outro_raw.mp3'
    spoken = cfg['spoken_text'].strip()
    if not spoken:
        raise ValueError('Outro narration text is empty.')
    marks = asyncio.run(_synth_tts(
        spoken, audio_cfg['tts_voice'], audio_cfg.get('tts_rate', '+0%'),
        audio_cfg.get('tts_pitch', '+0Hz'), raw,
    ))
    if not marks:
        raise PacingError('The speech provider returned no timings for the outro.')
    first_word, last_word = marks[0]['start'], marks[-1]['end']
    hold_sec = max(card_sec, last_word - first_word + 0.14)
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
    return outro, outro_start, outro_start + outro_sec


def build_timed_audio_and_timeline(beats: list[dict], theme_cfg: dict, work_dir: Path, out_aac: Path) -> tuple[float, list[dict]]:
    audio_cfg = theme_cfg['audio']
    voice = audio_cfg['tts_voice']
    rate = audio_cfg.get('tts_rate', '+0%')
    pitch = audio_cfg.get('tts_pitch', '+0Hz')
    sr = str(audio_cfg['sample_rate'])
    seg_files = []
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
            boundaries = asyncio.run(_synth_tts(spoken, voice, rate, pitch, raw_mp3))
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

        timed_beats.append({
            **beat,
            'start': beat_start,
            'voice_start': voice_start,
            'voice_end': voice_end,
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
    if not low <= cursor <= high:
        change = 'add a short, concrete example line' if cursor < low else 'cut setup and compress the explanation'
        raise PacingError(f'Synthesized runtime is {cursor:.1f}s (allowed {low}–{high}s); {change}.')
    if outro_cfg := theme_cfg.get('outro'):
        outro, outro_start, cursor = _build_outro_audio(
            outro_cfg, audio_cfg, work_dir, cursor, int(theme_cfg['visuals']['fps']),
        )
        seg_files.append(outro)
        timed_beats[-1]['end'] = outro_start
    concat_txt = work_dir / 'concat.txt'
    concat_txt.write_text('\n'.join(f"file '{p.name}'" for p in seg_files) + '\n', encoding='utf-8')
    _run_ffmpeg('-f', 'concat', '-safe', '0', '-i', str(concat_txt),
                '-c:a', 'aac', '-b:a', '192k', '-ar', sr, '-ac', '2', str(out_aac))
    return cursor, timed_beats
