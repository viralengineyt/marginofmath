import asyncio
from pathlib import Path
import random
import subprocess
from gtts import gTTS
import edge_tts


async def _synth_edge_tts(text: str, voice: str, out_mp3: Path) -> None:
    communicate = edge_tts.Communicate(text=text, voice=voice)
    await communicate.save(str(out_mp3))


def synthesize_narration(text: str, voice: str, out_mp3: Path) -> Path:
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    try:
        asyncio.run(_synth_edge_tts(text, voice, out_mp3))
    except Exception:
        tts = gTTS(text=text, lang="en")
        tts.save(str(out_mp3))
    if not out_mp3.exists() or out_mp3.stat().st_size < 10240:
        tts = gTTS(text=text, lang="en")
        tts.save(str(out_mp3))
    return out_mp3


def mix_audio_tracks(
    narration_mp3: Path,
    theme_cfg: dict,
    work_dir: Path,
    out_aac: Path,
) -> Path:
    sample_rate = theme_cfg["audio"].get("sample_rate", 44100)
    low_db, high_db = theme_cfg["audio"].get("bgm_gain_db_range", [-28.0, -22.0])
    bgm_gain_db = round(random.uniform(float(low_db), float(high_db)), 2)

    bgm_candidates = list(Path("config/themes/money_psychology/assets/bgm").glob("*.*"))
    norm_vo = work_dir / "vo_44k.wav"
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(narration_mp3),
            "-af", f"aresample={sample_rate}:async=1,pan=stereo|c0=c0|c1=c0",
            "-c:a", "pcm_s16le", str(norm_vo),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    if bgm_candidates:
        bgm_src = random.choice(bgm_candidates)
        subprocess.run(
            [
                "ffmpeg", "-y", "-stream_loop", "-1", "-i", str(bgm_src),
                "-i", str(norm_vo),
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
                "ffmpeg", "-y", "-i", str(norm_vo),
                "-c:a", "aac", "-b:a", "192k", "-ar", str(sample_rate),
                str(out_aac),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    return out_aac
