import asyncio
from pathlib import Path
import subprocess
import edge_tts


def _ffprobe_duration(media_path: Path) -> float:
    out = subprocess.check_output(
        [
            'ffprobe', '-v', 'error', '-show_entries', 'format=duration',
            '-of', 'default=noprint_wrappers=1:nokey=1', str(media_path),
        ],
        text=True,
    ).strip()
    return max(0.05, float(out))


async def _synth_tts(text: str, voice: str, rate: str, pitch: str, out_mp3: Path) -> None:
    comm = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
    await comm.save(str(out_mp3))


def _build_word_timed_chunks(spoken_text: str, start_t: float, end_t: float, words_per_chunk: int = 4) -> list[dict]:
    words = [w for w in spoken_text.split() if w.strip()]
    if not words:
        return []
    span = max(0.15, end_t - start_t)
    weights = [max(2, len(w)) for w in words]
    total_w = float(sum(weights))
    word_timings = []
    cur = start_t
    for w, wt in zip(words, weights):
        dur = span * (wt / total_w)
        word_timings.append({'word': w, 'start': cur, 'end': cur + dur})
        cur += dur
    word_timings[-1]['end'] = end_t

    chunks = []
    for i in range(0, len(word_timings), words_per_chunk):
        grp = word_timings[i : i + words_per_chunk]
        chunks.append({
            'text': ' '.join(item['word'] for item in grp),
            'start': grp[0]['start'],
            'end': grp[-1]['end'],
            'words': grp,
        })
    return chunks


def build_timed_audio_and_timeline(beats: list[dict], theme_cfg: dict, work_dir: Path, out_aac: Path) -> tuple[float, list[dict]]:
    audio_cfg = theme_cfg['audio']
    voice = audio_cfg['tts_voice']
    rate = audio_cfg.get('tts_rate', '+4%')
    pitch = audio_cfg.get('tts_pitch', '+0Hz')
    sr = int(audio_cfg.get('sample_rate', 44100))

    seg_files: list[Path] = []
    timed_beats: list[dict] = []
    cursor = 0.0

    for idx, beat in enumerate(beats):
        spoken = str(beat.get('spoken_text', '')).strip()
        pause_after = float(beat.get('pause_after_sec', 0.45))
        is_hook = (idx == 0) or (beat.get('story_role') == 'hook')
        beat_start = cursor

        if spoken:
            raw_mp3 = work_dir / f'beat_{idx:02d}_raw.mp3'
            wav_path = work_dir / f'beat_{idx:02d}_speech.wav'
            asyncio.run(_synth_tts(spoken, voice=voice, rate=rate, pitch=pitch, out_mp3=raw_mp3))
            # Boost hook vocal volume (+3.5 dB + crisp presence) so 0:00 grabs attention immediately
            af_filter = 'volume=3.5dB,acompressor=threshold=-16dB:ratio=2.5:attack=10:release=120' if is_hook else 'volume=0dB'
            subprocess.run(
                ['ffmpeg', '-y', '-i', str(raw_mp3), '-af', af_filter, '-ar', str(sr), '-ac', '1', str(wav_path)],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            speech_dur = _ffprobe_duration(wav_path)
            seg_files.append(wav_path)
            speech_end = cursor + speech_dur
            cursor = speech_end
        else:
            speech_end = cursor

        if pause_after > 0.02:
            sil_wav = work_dir / f'beat_{idx:02d}_pause.wav'
            subprocess.run(
                [
                    'ffmpeg', '-y', '-f', 'lavfi', '-i', f'anullsrc=r={sr}:cl=mono',
                    '-t', f'{pause_after:.3f}', str(sil_wav),
                ],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            seg_files.append(sil_wav)
            cursor += pause_after

        chunks = _build_word_timed_chunks(spoken, beat_start, speech_end, words_per_chunk=4)
        timed_beats.append({
            'story_role': beat.get('story_role', 'revelation'),
            'scene': beat.get('scene', 'explainer'),
            'pose': beat.get('pose', 'explaining_1'),
            'camera_motion': beat.get('camera_motion', 'zoom_in'),
            'badge_text': str(beat.get('badge_text', '')).strip(),
            'start': beat_start,
            'speech_end': speech_end,
            'end': cursor,
            'caption_chunks': chunks,
        })

    concat_txt = work_dir / 'concat.txt'
    concat_txt.write_text('\n'.join(f"file '{p.name}'" for p in seg_files) + '\n', encoding='utf-8')
    subprocess.run(
        [
            'ffmpeg', '-y', '-f', 'concat', '-safe', '0', '-i', str(concat_txt),
            '-c:a', 'aac', '-b:a', '192k', '-ar', str(sr), str(out_aac),
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    total_duration = max(0.5, cursor)
    return total_duration, timed_beats
