import json
from pathlib import Path
import subprocess


def inspect_video(video_path: Path, theme_cfg: dict) -> tuple[bool, str]:
    if not video_path.exists() or video_path.stat().st_size < 100_000:
        return False, 'Rendered MP4 missing or unexpectedly small.'
    probe = subprocess.run(
        ['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(video_path)],
        capture_output=True, text=True, check=False,
    )
    if probe.returncode:
        return False, f'ffprobe could not inspect the rendered MP4: {probe.stderr.strip()}'
    data = json.loads(probe.stdout)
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
    return True, 'OK'
