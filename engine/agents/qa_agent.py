from pathlib import Path

from engine.renderer.audio_mixer import measure_trailing_silence_sec
from engine.renderer.design_tokens import probe_media


def inspect_video(video_path: Path, theme_cfg: dict) -> tuple[bool, str]:
    if not video_path.exists() or video_path.stat().st_size < 100_000:
        return False, 'Rendered MP4 missing or unexpectedly small.'
    try:
        data = probe_media(video_path)
    except RuntimeError as exc:
        return False, f'Could not inspect the rendered MP4: {exc}'
    streams = data.get('streams', [])
    w, h = theme_cfg['visuals']['resolution']
    if not any(s.get('codec_type') == 'video' and (s.get('width'), s.get('height')) == (w, h) for s in streams):
        return False, f'Missing video stream at {w}×{h}.'
    if not any(s.get('codec_type') == 'audio' and s.get('channels') == 2 for s in streams):
        return False, 'Missing stereo audio stream after FFmpeg encoding.'
    duration = float(data.get('format', {}).get('duration', 0.0))
    low, high = theme_cfg['audio']['duration_sec']
    high += theme_cfg.get('outro', {}).get('max_duration_sec', 0)
    low, high = theme_cfg['audio'].get('final_duration_sec', (low, high))
    if not low - 0.1 <= duration <= high + 0.1:
        return False, f'Duration {duration:.1f}s outside configured window.'
    if (theme_cfg.get('visuals') or {}).get('resolution') == [1080, 1920]:
        tail_sec = measure_trailing_silence_sec(video_path)
        if tail_sec > 0.550:
            return False, f'Trailing audio silence {tail_sec * 1000:.0f}ms exceeds 550ms Short loop-settle limit.'
    return True, 'OK'
