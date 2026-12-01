import json
from pathlib import Path
import subprocess


def inspect_video(video_path: Path) -> tuple[bool, str]:
    if not video_path.exists() or video_path.stat().st_size < 100_000:
        return False, "Rendered MP4 missing or unexpectedly small."

    probe = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_streams", "-show_format",
            "-of", "json", str(video_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(probe.stdout)
    streams = data.get("streams", [])
    has_video = any(s.get("codec_type") == "video" for s in streams)
    has_stereo_audio = any(
        s.get("codec_type") == "audio" and int(s.get("channels", 0)) >= 2
        for s in streams
    )
    duration = float(data.get("format", {}).get("duration", 0.0))

    if not has_video:
        return False, "Missing video stream."
    if not has_stereo_audio:
        return False, "Missing stereo audio stream after FFmpeg mix."
    if duration < 20.0 or duration > 59.0:
        return False, f"Duration {duration:.1f}s outside Shorts target window."
    return True, "OK"
