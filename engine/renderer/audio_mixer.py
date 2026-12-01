import asyncio
import json
from pathlib import Path
import random
import subprocess
from gtts import gTTS
import edge_tts


async def _synth_edge_tts(text: str, voice: str, out_mp3: Path) -> None:
    communicate = edge_tts.Communicate(text=text, voice=voice, rate="-3%")
    await communicate.save(str(out_mp3))


def _probe_duration(media_path: Path) -> float:
    probe = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "json", str(media_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(probe.stdout)
    return float(data.get("format", {}).get("duration", 0.0))


def _synthesize_clip(text: str, voice: str, out_wav: Path, sample_rate: int) -> float:
    raw_mp3 = out_wav.with_suffix(".mp3")
    try:
        asyncio.run(_synth_edge_tts(text, voice, raw_mp3))
    except Exception:
        gTTS(text=text, lang="en").save(str(raw_mp3))

    if not raw_mp3.exists() or raw_mp3.stat().st_size < 2048:
        gTTS(text=text, lang="en").save(str(raw_mp3))

    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(raw_mp3),
            "-af", f"aresample={sample_rate}:async=1,pan=stereo|c0=c0|c1=c0",
            "-c:a", "pcm_s16le", str(out_wav),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return _probe_duration(out_wav)


def _make_silence(duration_sec: float, out_wav: Path, sample_rate: int) -> None:
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", f"anullsrc=r={sample_rate}:cl=stereo",
            "-t", f"{max(0.1, duration_sec):.3f}",
            "-c:a", "pcm_s16le", str(out_wav),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _split_live_caption_chunks(spoken_text: str, start_sec: float, speech_dur: float) -> list[dict]:
    words = spoken_text.split()
    if not words:
        return []
    chunk_size = 5
    chunks = [" ".join(words[i : i + chunk_size]) for i in range(0, len(words), chunk_size)]
    total_chars = sum(max(1, len(c)) for c in chunks)
    timeline: list[dict] = []
    cursor = start_sec
    for chunk in chunks:
        frac = max(1, len(chunk)) / total_chars
        dur = speech_dur * frac
        timeline.append({"start": cursor, "end": cursor + dur, "text": chunk})
        cursor += dur
    return timeline


def build_timed_audio_and_timeline(
    beats: list[dict],
    theme_cfg: dict,
    work_dir: Path,
    out_aac: Path,
) -> tuple[float, list[dict]]:
    sample_rate = int(theme_cfg["audio"].get("sample_rate", 44100))
    voice = theme_cfg["audio"]["tts_voice"]
    low_db, high_db = theme_cfg["audio"].get("bgm_gain_db_range", [-28.0, -22.0])
    bgm_gain_db = round(random.uniform(float(low_db), float(high_db)), 2)

    concat_list = work_dir / "concat_audio.txt"
    concat_lines: list[str] = []
    timed_beats: list[dict] = []
    cursor_sec = 0.0

    for idx, beat in enumerate(beats):
        spoken = (beat.get("spoken_text") or "").strip()
        pause_after = float(beat.get("pause_after_sec", 0.4))
        pause_after = max(0.25, min(1.8, pause_after))

        beat_start = cursor_sec
        speech_dur = 0.0
        caption_chunks: list[dict] = []

        if spoken:
            speech_wav = work_dir / f"beat_{idx:02d}_speech.wav"
            speech_dur = _synthesize_clip(spoken, voice=voice, out_wav=speech_wav, sample_rate=sample_rate)
            concat_lines.append(f"file '{speech_wav.as_posix()}'")
            caption_chunks = _split_live_caption_chunks(spoken, start_sec=beat_start, speech_dur=speech_dur)
            cursor_sec += speech_dur

        silence_wav = work_dir / f"beat_{idx:02d}_pause.wav"
        _make_silence(pause_after, out_wav=silence_wav, sample_rate=sample_rate)
        concat_lines.append(f"file '{silence_wav.as_posix()}'")
        cursor_sec += pause_after

        timed_beats.append(
            {
                "start": beat_start,
                "end": cursor_sec,
                "speech_end": beat_start + speech_dur,
                "scene": beat.get("scene", "explainer"),
                "pose": beat.get("pose", "explaining_a"),
                "badge_text": (beat.get("badge_text") or "").strip(),
                "caption_chunks": caption_chunks,
            }
        )

    concat_list.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")
    full_vo = work_dir / "full_vo_44k.wav"
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
            "-c:a", "pcm_s16le", str(full_vo),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    total_duration = _probe_duration(full_vo)
    if timed_beats:
        timed_beats[-1]["end"] = total_duration

    bgm_candidates = list(Path("config/themes/money_psychology/assets/bgm").glob("*.*"))
    if bgm_candidates:
        bgm_src = random.choice(bgm_candidates)
        subprocess.run(
            [
                "ffmpeg", "-y", "-stream_loop", "-1", "-i", str(bgm_src),
                "-i", str(full_vo),
                "-filter_complex",
                f"[0:a]aresample={sample_rate}:async=1,pan=stereo|c0=c0|c1=c0,volume={bgm_gain_db}dB[bgm];"
                f"[1:a]aresample={sample_rate}:async=1,pan=stereo|c0=c0|c1=c0[vo];"
                f"[vo][bgm]amix=inputs=2:duration=first:dropout_transition=2[mix]",
                "-map", "[mix]", "-c:a", "aac", "-b:a", "192k", "-ar", str(sample_rate),
                str(out_aac),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(full_vo),
                "-c:a", "aac", "-b:a", "192k", "-ar", str(sample_rate),
                str(out_aac),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    return total_duration, timed_beats
