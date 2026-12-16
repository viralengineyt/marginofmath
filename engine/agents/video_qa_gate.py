"""Permanent dual-format MP4 pixel/audio QA gate and Gemini Multimodal Vision self-upgrading rule learner."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageStat

from engine.agents.script_packaging_rules import (
    validate_human_voice,
    validate_universal_money_math_purity,
)
from engine.agents.strategy_store import (
    AUTO_QA_RULES_CAP,
    DEFAULT_LEARNED_RULES_PATH,
    append_auto_learned_qa_rules,
    load_learned_edit_rules,
)
from engine.llm_client import GEMINI_MULTIMODAL_CHAIN, generate_vision_json
from engine.renderer.design_tokens import boxes_overlap, ffmpeg_bin, load_mono_font, load_sans_font


@dataclass
class QAGateResult:
    passed: bool
    failed_gates: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    filmstrip_path: str = ''


def _parse_rate_frac(val: str) -> float:
    txt = str(val or '').strip()
    if '/' in txt:
        num, den = txt.split('/', 1)
        try:
            d = float(den)
            return float(num) / d if d > 0 else 0.0
        except ValueError:
            return 0.0
    try:
        return float(txt)
    except ValueError:
        return 0.0


def probe_video_stream(video_path: Path) -> dict[str, Any]:
    """Read width, height, fps, r_frame_rate, avg_frame_rate, and A/V durations from ffprobe/ffmpeg."""
    ff = ffmpeg_bin()
    ffprobe = shutil.which('ffprobe') or (
        str(Path(ff).with_name('ffprobe.exe' if os.name == 'nt' else 'ffprobe'))
        if Path(ff).with_name('ffprobe.exe' if os.name == 'nt' else 'ffprobe').exists()
        else None
    )
    if ffprobe:
        fp_proc = subprocess.run(
            [
                ffprobe, '-v', 'error',
                '-show_entries', 'stream=codec_type,width,height,r_frame_rate,avg_frame_rate,duration',
                '-of', 'json', str(video_path),
            ],
            capture_output=True, text=True, check=False,
        )
        if fp_proc.returncode == 0 and fp_proc.stdout.strip():
            try:
                data = json.loads(fp_proc.stdout)
                v_st = next((s for s in (data.get('streams') or []) if s.get('codec_type') == 'video'), None)
                a_st = next((s for s in (data.get('streams') or []) if s.get('codec_type') == 'audio'), None)
                if v_st:
                    r_str = str(v_st.get('r_frame_rate') or '60/1')
                    avg_str = str(v_st.get('avg_frame_rate') or r_str)
                    avg_fps = _parse_rate_frac(avg_str) or _parse_rate_frac(r_str) or 60.0
                    v_dur = float(v_st.get('duration') or 0.0)
                    a_dur = float(a_st.get('duration') or 0.0) if a_st else 0.0
                    return {
                        'width': int(v_st.get('width') or 0),
                        'height': int(v_st.get('height') or 0),
                        'fps': round(avg_fps, 4),
                        'r_frame_rate': r_str,
                        'avg_frame_rate': avg_str,
                        'duration_sec': v_dur or a_dur,
                        'video_duration_sec': v_dur,
                        'audio_duration_sec': a_dur,
                    }
            except (ValueError, KeyError, TypeError):
                pass

    proc = subprocess.run([ff, '-i', str(video_path)], capture_output=True, text=True, check=False)
    info = proc.stderr or ''
    width, height = 0, 0
    fps = 60.0
    duration_sec = 0.0
    for line in info.splitlines():
        if 'Video:' in line:
            dims = re.search(r'\b(\d{3,5})x(\d{3,5})\b', line)
            if dims:
                width, height = int(dims.group(1)), int(dims.group(2))
            fps_m = re.search(r'\b(\d+(?:\.\d+)?)\s*fps\b', line)
            if fps_m:
                fps = float(fps_m.group(1))
        dur_m = re.search(r'Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)', line)
        if dur_m:
            duration_sec = int(dur_m.group(1)) * 3600 + int(dur_m.group(2)) * 60 + float(dur_m.group(3))
    r_frac = f'{round(fps)}/1' if abs(fps - round(fps)) < 1e-3 else f'{fps:.3f}/1'
    return {
        'width': width,
        'height': height,
        'fps': round(fps, 4),
        'r_frame_rate': r_frac,
        'avg_frame_rate': r_frac,
        'duration_sec': duration_sec,
        'video_duration_sec': duration_sec,
        'audio_duration_sec': 0.0,
    }


def _decode_first_and_last_full_frames(video_path: Path, width: int, height: int, duration_sec: float) -> tuple[Image.Image | None, Image.Image | None]:
    """Decode exact full-resolution Frame 0 and final Frame N-1 for Short loop-seam verification."""
    if width <= 0 or height <= 0:
        return None, None
    ff = ffmpeg_bin()
    fsize = width * height * 3

    p0 = subprocess.Popen(
        [ff, '-v', 'error', '-i', str(video_path), '-frames:v', '1', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'],
        stdout=subprocess.PIPE,
    )
    buf0 = p0.stdout.read(fsize) if p0.stdout else b''
    if p0.stdout:
        p0.stdout.close()
    p0.wait()
    f0 = Image.frombytes('RGB', (width, height), buf0) if len(buf0) == fsize else None

    seek_back = max(0.0, float(duration_sec) - 0.65)
    p1 = subprocess.Popen(
        [
            ff, '-v', 'error',
            *([] if seek_back <= 0.05 else ['-ss', f'{seek_back:.3f}']),
            '-i', str(video_path), '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-',
        ],
        stdout=subprocess.PIPE,
    )
    last_buf = b''
    if p1.stdout:
        while True:
            chunk = p1.stdout.read(fsize)
            if len(chunk) < fsize:
                break
            last_buf = chunk
        p1.stdout.close()
    p1.wait()
    f_last = Image.frombytes('RGB', (width, height), last_buf) if len(last_buf) == fsize else None
    return f0, f_last


def _analyze_audio_pauses(
    video_path: Path,
    *,
    rms_threshold: float = 0.048,
    silence_threshold: float = 0.005,
    min_pause_ms: int = 280,
    max_pause_ms: int = 650,
) -> dict[str, Any]:
    """Extract 16kHz mono PCM, detect breath pauses + RMS floor (dBFS), and trailing silence."""
    ff = ffmpeg_bin()
    proc = subprocess.run(
        [ff, '-v', 'error', '-i', str(video_path), '-vn', '-ac', '1', '-ar', '16000', '-f', 's16le', '-'],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0 or len(proc.stdout) < 320:
        return {'ok': False, 'error': 'Missing or undecodable audio stream.', 'pause_count': 0, 'trailing_ms': 0.0}

    sample_count = len(proc.stdout) // 2
    pcm = struct.unpack('<' + 'h' * sample_count, proc.stdout[: sample_count * 2])
    win = 160  # 10ms windows @ 16kHz
    rms_vals = [
        math.sqrt(sum((s / 32768.0) ** 2 for s in pcm[i : i + win]) / win)
        for i in range(0, len(pcm) - win + 1, win)
    ]
    if not rms_vals:
        return {'ok': False, 'error': 'Empty RMS audio envelope.', 'pause_count': 0, 'trailing_ms': 0.0}

    total_ms = len(rms_vals) * 10
    pauses: list[tuple[int, int, int, float]] = []
    run_start_idx: int | None = None
    for idx, val in enumerate(rms_vals):
        if val < rms_threshold:
            if run_start_idx is None:
                run_start_idx = idx
        elif run_start_idx is not None:
            start_ms = run_start_idx * 10
            end_ms = idx * 10
            dur_ms = end_ms - start_ms
            if start_ms > 50 and end_ms < total_ms - 150 and min_pause_ms <= dur_ms <= max_pause_ms:
                seg_vals = rms_vals[run_start_idx:idx]
                seg_rms = math.sqrt(sum(v * v for v in seg_vals) / max(1, len(seg_vals)))
                seg_db = round(20.0 * math.log10(max(1e-9, seg_rms)), 2)
                pauses.append((start_ms, end_ms, dur_ms, seg_db))
            run_start_idx = None

    # Measure trailing digital silence (< silence_threshold, i.e., -46 dBFS)
    trailing_sil_wins = 0
    for val in reversed(rms_vals):
        if val < silence_threshold:
            trailing_sil_wins += 1
        else:
            break
    trailing_ms = float(trailing_sil_wins * 10)

    pause_dbs = [p[3] for p in pauses]
    return {
        'ok': True,
        'total_ms': float(total_ms),
        'pause_count': len(pauses),
        'pauses_ms': [(p[0], p[1], p[2]) for p in pauses[:32]],
        'pause_rms_dbfs': pause_dbs[:32],
        'min_pause_dbfs': min(pause_dbs) if pause_dbs else None,
        'max_pause_dbfs': max(pause_dbs) if pause_dbs else None,
        'trailing_ms': trailing_ms,
        'min_rms': round(min(rms_vals), 5),
        'median_rms': round(sorted(rms_vals)[len(rms_vals) // 2], 5),
    }


def generate_qa_filmstrip(
    video_path: Path,
    out_path: Path,
    *,
    content_mode: str = 'short',
    timestamps: list[float] | None = None,
    chapters: list[dict[str, Any]] | None = None,
) -> Path:
    """Export a clean multi-frame filmstrip grid (qa_filmstrip.png) covering key moments across the video."""
    video_path = Path(video_path)
    out_path = Path(out_path)
    stream = probe_video_stream(video_path)
    dur = max(1.0, float(stream.get('duration_sec') or 1.0))

    if timestamps:
        sample_ts = [max(0.0, min(max(0.0, dur - 0.05), float(ts))) for ts in timestamps]
    elif content_mode == 'short':
        raw_ts = [0.0, 2.5, 12.0, 17.5, 18.0, 22.0, 29.0, 36.0, 41.5, max(0.0, dur - 0.5), max(0.0, dur - 0.05)]
        sample_ts = [min(max(0.0, dur - 0.05), ts) for ts in raw_ts if ts <= dur + 0.05]
    else:
        chap_ts = [float(c.get('start_sec', 0.0)) + 0.2 for c in (chapters or []) if isinstance(c, dict)]
        even_ts = [round((dur - 0.5) * i / 8.0, 2) for i in range(9)]
        sample_ts = sorted({round(max(0.0, min(dur - 0.1, x)), 2) for x in [*even_ts, *chap_ts, max(0.0, dur - 0.5)]})[:12]

    tile_w = 320 if content_mode == 'short' else 480
    tile_h = round(tile_w * (stream['height'] / max(1, stream['width']))) if stream['width'] > 0 else (568 if content_mode == 'short' else 270)
    ff = ffmpeg_bin()
    tiles: list[tuple[float, Image.Image]] = []
    for ts in sample_ts:
        cmd = [
            ff, '-v', 'error', '-ss', f'{ts:.3f}', '-i', str(video_path),
            '-frames:v', '1', '-vf', f'scale={tile_w}:{tile_h}:flags=area',
            '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-',
        ]
        res = subprocess.run(cmd, capture_output=True, check=False)
        if len(res.stdout) >= tile_w * tile_h * 3:
            img = Image.frombytes('RGB', (tile_w, tile_h), res.stdout[: tile_w * tile_h * 3])
            tiles.append((ts, img))

    if not tiles:
        raise RuntimeError(f'Could not extract filmstrip frames from {video_path}')

    cols = 4 if len(tiles) >= 8 else max(1, min(4, len(tiles)))
    rows = math.ceil(len(tiles) / cols)
    pad = 14
    sheet = Image.new('RGB', (cols * tile_w + (cols + 1) * pad, rows * tile_h + (rows + 1) * pad), '#1F1E1D')
    draw = ImageDraw.Draw(sheet)
    try:
        font = load_mono_font({}, 16)
    except Exception:
        font = load_sans_font({}, 16)
    for idx, (ts, tile) in enumerate(tiles):
        r, c = divmod(idx, cols)
        x = pad + c * (tile_w + pad)
        y = pad + r * (tile_h + pad)
        sheet.paste(tile, (x, y))
        draw.rounded_rectangle((x + 6, y + 6, x + 94, y + 30), radius=6, fill='#16202A')
        draw.text((x + 12, y + 18), f'{ts:.2f}s', font=font, fill='#FAF9F5', anchor='lm')

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, format='PNG')
    return out_path


def _normalize_metric_str(val: str) -> str:
    s = re.sub(r'\s+', '', str(val or '').strip()).replace(',', '')
    return s.casefold()


def _collect_planned_transition_times(tele: dict[str, Any]) -> list[float]:
    """Collect planned scene and chapter transition timestamps (seconds > 0)."""
    times: list[float] = []
    for chap in (tele.get('chapters') or []):
        if isinstance(chap, dict) and chap.get('start_sec') is not None:
            t_val = float(chap['start_sec'])
            if t_val > 0.0:
                times.append(t_val)
    for item in (tele.get('scene_transitions') or tele.get('scene_transition_times') or []):
        if isinstance(item, dict):
            raw = item.get('start_sec', item.get('t_sec'))
            if raw is not None and float(raw) > 0.0:
                times.append(float(raw))
        elif isinstance(item, (int, float)) and float(item) > 0.0:
            times.append(float(item))
    return times


def _is_near_planned_transition(
    frame_idx: int,
    fps: float,
    transition_times: list[float],
    window_sec: float = 0.25,
) -> bool:
    """Return True when frame_idx falls within +-window_sec of any planned transition."""
    if not transition_times:
        return False
    t_sec = frame_idx / max(1.0, fps)
    return any(abs(t_sec - ts) <= window_sec for ts in transition_times)


def run_mp4_qa_gate(
    video_path: Path,
    telemetry_path: Path | dict[str, Any] | None = None,
    content_mode: str = 'short',
    thumb_path: Path | None = None,
    *,
    filmstrip_path: Path | None = None,
    rules_path: Path = DEFAULT_LEARNED_RULES_PATH,
    min_stage_std: float = 8.0,
    spike_ratio_limit: float = 3.5,
    pause_rms_threshold: float = 0.048,
    max_trailing_silence_ms: float = 320.0,
    loop_diff_limit: float = 0.025,
    min_thumb_std: float = 28.0,
    strict_resolution: bool = True,
    strict_fps: bool = True,
    expected_fps: float = 60.0,
    max_av_sync_drift_sec: float = 0.10,
    min_pauses_override: int | None = None,
    min_diff_spike_abs: float = 6.0,
    max_joint_jump_deg: float | None = None,
    min_pause_dbfs: float = -45.0,
    max_pause_dbfs: float = -26.0,
) -> QAGateResult:
    """Audit EVERY rendered MP4 frame + PCM waveform + telemetry against all deterministic QA gates."""
    video_path = Path(video_path)
    failed_gates: list[str] = []
    reasons: list[str] = []
    loaded_rules = load_learned_edit_rules(rules_path, max_rules=AUTO_QA_RULES_CAP)
    metrics: dict[str, Any] = {
        'content_mode': content_mode,
        'video_path': str(video_path),
        'learned_rules_count': len(loaded_rules),
    }

    if not video_path.exists() or video_path.stat().st_size < 512:
        return QAGateResult(
            passed=False,
            failed_gates=['stream'],
            reasons=[f'Missing or empty video file: {video_path}'],
            metrics=metrics,
        )

    stream = probe_video_stream(video_path)
    w, h = int(stream['width']), int(stream['height'])
    fps = float(stream['fps'] or 60.0)
    r_fps_val = _parse_rate_frac(str(stream.get('r_frame_rate') or '')) or fps
    metrics.update({
        'width': w,
        'height': h,
        'fps': fps,
        'r_frame_rate': stream.get('r_frame_rate', f'{round(fps)}/1'),
        'avg_frame_rate': stream.get('avg_frame_rate', f'{round(fps)}/1'),
        'duration_sec': round(stream['duration_sec'], 3),
    })

    expected_w, expected_h = (1080, 1920) if content_mode == 'short' else (1920, 1080)
    if strict_resolution and (w != expected_w or h != expected_h):
        failed_gates.append('gate6_resolution')
        reasons.append(f'Expected {expected_w}x{expected_h} for {content_mode}, got {w}x{h}.')
    if strict_fps and (not (expected_fps - 0.5 <= fps <= expected_fps + 0.5) or abs(r_fps_val - expected_fps) > 0.5):
        failed_gates.append('gate6_fps')
        reasons.append(
            f"Gate 6 FPS failed: expected {expected_fps:.0f}fps (59.5..60.5), got fps={fps:.2f} "
            f"(r_frame_rate={stream.get('r_frame_rate')})."
        )

    # Load telemetry dict/path early so upper-body anti-statue crop tracks Finley accurately.
    tele: dict[str, Any] = {}
    if isinstance(telemetry_path, dict):
        tele = telemetry_path
    elif telemetry_path is not None:
        tp = Path(telemetry_path)
        if tp.exists():
            try:
                tele = json.loads(tp.read_text(encoding='utf-8'))
            except (json.JSONDecodeError, OSError) as exc:
                failed_gates.append('telemetry')
                reasons.append(f'Invalid telemetry JSON at {tp}: {exc}')
        else:
            failed_gates.append('telemetry')
            reasons.append(f'Missing telemetry JSON at {tp}.')

    tele_frames_by_idx: dict[int, dict[str, Any]] = {}
    for fr in (tele.get('frames') or []):
        if isinstance(fr, dict) and 'frame_idx' in fr:
            tele_frames_by_idx[int(fr['frame_idx'])] = fr

    # Decode EVERY frame 0..N-1 cleanly via proportional area scale (preserving all stage bands & spatial variance).
    aw, ah = (360, 640) if h > w else (480, 270)
    sx_scale = aw / max(1, w or expected_w)
    sy_scale = ah / max(1, h or expected_h)
    y0_px, y1_px = (220, 980) if content_mode == 'short' else (180, 920)
    base_h = 1920.0 if content_mode == 'short' else 1080.0
    sy0 = max(0, round(y0_px * (ah / base_h)))
    sy1 = min(ah, max(sy0 + 8, round(y1_px * (ah / base_h))))

    ff = ffmpeg_bin()
    proc = subprocess.Popen(
        [ff, '-v', 'error', '-i', str(video_path), '-vf', f'scale={aw}:{ah}:flags=area', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'],
        stdout=subprocess.PIPE,
    )
    fsize = aw * ah * 3
    prev_img: Image.Image | None = None
    prev_finley_crop: Image.Image | None = None
    prev_crop_box: tuple[int, int, int, int] | None = None
    min_std = float('inf')
    min_std_frame = -1
    frame_diffs: list[tuple[int, float]] = []
    finley_upper_diffs: list[tuple[int, float | None]] = []
    frame_count = 0
    if proc.stdout:
        while True:
            buf = proc.stdout.read(fsize)
            if len(buf) < fsize:
                break
            im = Image.frombytes('RGB', (aw, ah), buf)
            zone = im.crop((0, sy0, aw, sy1)).convert('L')
            st = float(ImageStat.Stat(zone).stddev[0])
            if st < min_std:
                min_std = st
                min_std_frame = frame_count
            if prev_img is not None:
                diff_rms = sum(ImageStat.Stat(ImageChops.difference(prev_img, im)).rms) / 3.0
                frame_diffs.append((frame_count, diff_rms))

            # Track Finley's upper-body crop variance for Anti-Statue Gate.
            tfr = tele_frames_by_idx.get(frame_count)
            finley_visible = True
            if tfr is not None:
                f_mode = str(tfr.get('framing_mode') or '')
                fcx = float(tfr.get('finley_cx', expected_w / 2.0))
                fy = float(tfr.get('finley_y', expected_h * 0.35))
                fsz = float(tfr.get('finley_size', 640.0))
                if f_mode in ('fullscreen_data', 'pip_reaction') or fcx < 0 or fcx > (w or expected_w):
                    finley_visible = False
                    crop_box = None
                else:
                    cx_a = round(fcx * sx_scale)
                    top_a = round(fy * sy_scale)
                    half_w_a = max(16, round(fsz * 0.24 * sx_scale))
                    bot_a = min(ah, top_a + max(24, round(fsz * 0.56 * sy_scale)))
                    crop_box = (max(0, cx_a - half_w_a), max(0, top_a), min(aw, cx_a + half_w_a), max(8, bot_a))
            else:
                # Default Finley upper-body zone when telemetry isn't provided
                crop_box = (
                    (round(60 * sx_scale), round(650 * sy_scale), round(720 * sx_scale), round(1220 * sy_scale))
                    if content_mode == 'short'
                    else (round(180 * sx_scale), round(220 * sy_scale), round(1740 * sx_scale), round(780 * sy_scale))
                )

            if finley_visible and crop_box is not None and crop_box[2] > crop_box[0] + 4 and crop_box[3] > crop_box[1] + 4:
                cur_crop = im.crop(crop_box).convert('L')
                if prev_finley_crop is not None and prev_crop_box == crop_box:
                    u_diff = float(ImageStat.Stat(ImageChops.difference(prev_finley_crop, cur_crop)).stddev[0])
                    finley_upper_diffs.append((frame_count, u_diff))
                else:
                    finley_upper_diffs.append((frame_count, None))
                prev_finley_crop = cur_crop
                prev_crop_box = crop_box
            else:
                finley_upper_diffs.append((frame_count, None))
                prev_finley_crop = None
                prev_crop_box = None

            prev_img = im
            frame_count += 1
        proc.stdout.close()
    rc = proc.wait()

    metrics['decoded_frames'] = frame_count
    metrics['min_stage_std'] = round(min_std, 3) if frame_count else 0.0
    metrics['min_stage_std_frame'] = min_std_frame
    if rc != 0 or frame_count < 2:
        failed_gates.append('stream')
        reasons.append(f'Failed decoding frames from {video_path} (rc={rc}, frames={frame_count}).')
        return QAGateResult(passed=False, failed_gates=failed_gates, reasons=reasons, metrics=metrics)

    # Gate 1: Zero blank frames across 0..N-1.
    if min_std < min_stage_std:
        failed_gates.append('gate1_blank_frame')
        reasons.append(
            f'Gate 1 failed: blank/empty card zone at frame {min_std_frame} (t={min_std_frame / fps:.2f}s), '
            f'pixel std {min_std:.2f} < {min_stage_std:.1f}.'
        )

    # Gate 2: Zero sudden teleport / double-arm single-frame spikes across all frames
    # (exempting planned scene/chapter transition timestamps +-0.25s).
    transition_times = _collect_planned_transition_times(tele)
    non_boundary_diffs = [
        (fi, d) for fi, d in frame_diffs
        if not _is_near_planned_transition(fi, fps, transition_times, window_sec=0.25)
    ]
    eval_diffs = non_boundary_diffs if non_boundary_diffs else frame_diffs
    sorted_diffs = sorted(d for _, d in eval_diffs)
    p95_diff = sorted_diffs[int(0.95 * (len(sorted_diffs) - 1))] if sorted_diffs else 0.0
    max_frame_idx, max_diff = max(eval_diffs, key=lambda x: x[1], default=(0, 0.0))
    eff_spike_ratio = spike_ratio_limit * (2.0 if fps >= 48.0 else 1.0)
    spike_limit = max(min_diff_spike_abs, eff_spike_ratio * p95_diff)
    metrics['p95_frame_diff_rms'] = round(p95_diff, 3)
    metrics['max_frame_diff_rms'] = round(max_diff, 3)
    metrics['max_frame_diff_idx'] = max_frame_idx
    metrics['diff_spike_ratio'] = round(max_diff / max(1e-6, p95_diff), 3)
    metrics['planned_transition_exemptions'] = len(transition_times)
    if max_diff > spike_limit:
        failed_gates.append('gate2_motion_spike')
        reasons.append(
            f'Gate 2 failed: sudden jump at frame {max_frame_idx} (t={max_frame_idx / fps:.2f}s) '
            f'RMS diff={max_diff:.2f} exceeds {spike_ratio_limit:.1f}x p95 ({p95_diff:.2f}).'
        )

    # Anti-Statue Gate: fail if Finley's upper-body pixel variance stays static (~0 across any 1.5s window, accounting for H.264 quantization floor).
    statue_win = max(3, round(1.5 * fps))
    statue_window_found = None
    if len(finley_upper_diffs) >= statue_win:
        for i_w in range(len(finley_upper_diffs) - statue_win + 1):
            slice_vals = [d for _, d in finley_upper_diffs[i_w : i_w + statue_win]]
            if all(v is not None for v in slice_vals) and max(float(v) for v in slice_vals) <= 0.12:
                statue_window_found = finley_upper_diffs[i_w][0]
                break
    metrics['anti_statue_ok'] = statue_window_found is None
    if statue_window_found is not None:
        failed_gates.append('gate_anti_statue')
        reasons.append(
            f'Anti-Statue Gate failed: Finley upper-body pixel variance stayed static (std == 0) '
            f'across 1.5s window starting at frame {statue_window_found} (t={statue_window_found / fps:.2f}s).'
        )

    # Telemetry Gates: Left-Stage Inward Pointing, Joint Smoothness, Center-Stage Symmetry/Occlusion, Caption Centering, Hero Metric Sync.
    if tele.get('frames'):
        stage_half_w = float(tele.get('width') or w or expected_w) / 2.0
        bad_point = next(
            (
                fr
                for fr in tele['frames']
                if isinstance(fr, dict)
                and fr.get('has_chart')
                and str(fr.get('card_side') or 'right') != 'left'
                and float(fr.get('finley_cx', stage_half_w)) < stage_half_w
                and float(fr.get('wrist_x', 0.0)) <= float(fr.get('finley_cx', 0.0)) + 25.0
            ),
            None,
        )
        metrics['inward_pointing_ok'] = bad_point is None
        if bad_point is not None:
            failed_gates.append('gate3_outward_pointing')
            reasons.append(
                f"Gate 3 failed: Finley left-stage outward pointing at frame {bad_point.get('frame_idx')} "
                f"(finley_cx={bad_point.get('finley_cx')}, wrist_x={bad_point.get('wrist_x')})."
            )

        # Finley Joint Smoothness Gate (660 deg/sec -> 11.0 deg/frame at 60fps, 22.0 deg/frame at 30fps)
        eff_max_joint_jump = (
            float(max_joint_jump_deg)
            if max_joint_jump_deg is not None
            else round(660.0 / max(1.0, fps), 3)
        )
        metrics['max_joint_jump_limit_deg'] = eff_max_joint_jump
        joint_keys = (
            'left_shoulder_deg', 'left_elbow_deg', 'left_wrist_deg',
            'right_shoulder_deg', 'right_elbow_deg', 'right_wrist_deg',
            'head_tilt_deg', 'torso_lean_deg', 'tie_swing_deg',
        )
        max_j_delta = 0.0
        bad_j_info = None
        sorted_tframes = sorted(
            [fr for fr in tele['frames'] if isinstance(fr, dict) and 'frame_idx' in fr],
            key=lambda x: int(x['frame_idx']),
        )
        for prev_f, cur_f in zip(sorted_tframes, sorted_tframes[1:]):
            if int(cur_f['frame_idx']) - int(prev_f['frame_idx']) != 1:
                continue
            ja = prev_f.get('joint_angles')
            jb = cur_f.get('joint_angles')
            if not (isinstance(ja, dict) and isinstance(jb, dict)):
                continue
            for jk in joint_keys:
                if jk in ja and jk in jb:
                    dj = abs(float(jb[jk]) - float(ja[jk]))
                    if dj > max_j_delta:
                        max_j_delta = dj
                    if dj > eff_max_joint_jump and bad_j_info is None:
                        bad_j_info = (int(cur_f['frame_idx']), jk, round(dj, 2))
        metrics['max_joint_jump_deg'] = round(max_j_delta, 2)
        if bad_j_info is not None:
            failed_gates.append('gate_joint_smoothness')
            reasons.append(
                f'Joint Smoothness Gate failed: {bad_j_info[1]} jumped {bad_j_info[2]} deg/frame '
                f'at frame {bad_j_info[0]} (> {eff_max_joint_jump:.1f} deg/frame).'
            )

        # Center-Stage Symmetry & Zero-Occlusion Gate
        bad_sym = None
        bad_occ = None
        bad_cap = None
        for fr in sorted_tframes:
            if str(fr.get('framing_mode') or '') == 'center_stage':
                fcx = float(fr.get('finley_cx', stage_half_w))
                if abs(fcx - stage_half_w) > 5.0 and bad_sym is None:
                    bad_sym = (int(fr.get('frame_idx', 0)), fcx, stage_half_w)
                hb = fr.get('finley_head_box')
                tbs = fr.get('text_boxes') or []
                if isinstance(hb, (list, tuple)) and len(hb) == 4:
                    hb_t = (int(hb[0]), int(hb[1]), int(hb[2]), int(hb[3]))
                    for tb in tbs:
                        if isinstance(tb, (list, tuple)) and len(tb) == 4:
                            tb_t = (int(tb[0]), int(tb[1]), int(tb[2]), int(tb[3]))
                            if boxes_overlap(tb_t, hb_t, pad=0) and bad_occ is None:
                                bad_occ = (int(fr.get('frame_idx', 0)), tb_t, hb_t)
            if fr.get('caption_cx') is not None:
                ccx = float(fr['caption_cx'])
                if abs(ccx - stage_half_w) > 10.0 and bad_cap is None:
                    bad_cap = (int(fr.get('frame_idx', 0)), ccx, stage_half_w)

        metrics['center_stage_symmetry_ok'] = bad_sym is None
        metrics['center_stage_zero_occlusion_ok'] = bad_occ is None
        metrics['caption_centering_ok'] = bad_cap is None
        if bad_sym is not None:
            failed_gates.append('gate_center_stage_symmetry')
            reasons.append(
                f'Center-Stage Symmetry Gate failed at frame {bad_sym[0]}: '
                f'finley_cx={bad_sym[1]:.1f} deviates from center {bad_sym[2]:.1f} by > 5px.'
            )
        if bad_occ is not None:
            failed_gates.append('gate_center_stage_occlusion')
            reasons.append(
                f'Center-Stage Zero-Occlusion Gate failed at frame {bad_occ[0]}: '
                f'text box {bad_occ[1]} overlaps Finley head box {bad_occ[2]}.'
            )
        if bad_cap is not None:
            failed_gates.append('gate_caption_centering')
            reasons.append(
                f'Caption Centering Gate failed at frame {bad_cap[0]}: '
                f'caption_cx={bad_cap[1]:.1f} deviates from {bad_cap[2]:.1f} by > 10px.'
            )

    # Spoken-vs-Chart Hero Metric Consistency Gate
    chart_checks = tele.get('chart_sync_checks') or []
    bad_sync = None
    for chk in chart_checks:
        if not isinstance(chk, dict):
            continue
        sp_m = _normalize_metric_str(chk.get('spoken_hero_metric', ''))
        ch_m = _normalize_metric_str(chk.get('chart_hero_metric', ''))
        if sp_m and ch_m and sp_m != ch_m:
            bad_sync = (chk.get('scene_idx', 0), chk.get('spoken_hero_metric'), chk.get('chart_hero_metric'))
            break
    metrics['spoken_chart_consistency_ok'] = bad_sync is None
    if bad_sync is not None:
        failed_gates.append('gate_spoken_chart_consistency')
        reasons.append(
            f'Spoken-vs-Chart Hero Metric Consistency Gate failed at scene {bad_sync[0]}: '
            f'narration {bad_sync[1]!r} != chart hero {bad_sync[2]!r}.'
        )

    # 4-Second Pattern-Interrupt Gate: sub_beat_events interval must never exceed 4.2s
    if 'sub_beat_events' in tele:
        sb_events = sorted(
            [ev for ev in (tele.get('sub_beat_events') or []) if isinstance(ev, dict) and 't_sec' in ev],
            key=lambda x: float(x['t_sec']),
        )
        max_sb_gap = 0.0
        if not sb_events and float(stream.get('duration_sec') or 0.0) > 4.2:
            max_sb_gap = float(stream.get('duration_sec') or 0.0)
        else:
            for e0, e1 in zip(sb_events, sb_events[1:]):
                gap = float(e1['t_sec']) - float(e0['t_sec'])
                if gap > max_sb_gap:
                    max_sb_gap = gap
            if sb_events and float(stream.get('duration_sec') or 0.0) - float(sb_events[-1]['t_sec']) > 4.2:
                max_sb_gap = max(max_sb_gap, float(stream.get('duration_sec') or 0.0) - float(sb_events[-1]['t_sec']))
        metrics['max_sub_beat_interval_sec'] = round(max_sb_gap, 3)
        metrics['pattern_interrupt_4s_ok'] = max_sb_gap <= 4.2
        if max_sb_gap > 4.2:
            failed_gates.append('gate_pattern_interrupt_4s')
            reasons.append(
                f'4-Second Pattern-Interrupt Gate failed: sub_beat_events gap {max_sb_gap:.2f}s > 4.20s.'
            )

    # Anti-AI-Slop & Universal Math Purity Gate
    qa_text_blob = ' '.join(
        part for part in (
            str(tele.get('title') or ''),
            str(tele.get('margin_rule') or ''),
            str(tele.get('narration_text') or ''),
            ' '.join(str(c) for c in (tele.get('caption_chunks') or [])),
        )
        if part
    )
    if qa_text_blob.strip():
        slop_err = validate_human_voice(qa_text_blob)
        purity_err = validate_universal_money_math_purity(qa_text_blob)
        metrics['anti_ai_slop_ok'] = not bool(slop_err)
        metrics['universal_math_purity_ok'] = not bool(purity_err)
        if slop_err or purity_err:
            failed_gates.append('gate_anti_ai_slop_and_purity')
            reasons.append(slop_err or purity_err)

    # Thumbnail Word-Count (<= 3 words) & Non-Duplication Gate
    thumb_txt = str(tele.get('thumbnail_text') or '').strip()
    title_txt = str(tele.get('title') or '').strip()
    if thumb_txt:
        thumb_words = [w for w in thumb_txt.split() if w]
        dup_title = bool(title_txt and thumb_txt.casefold() == title_txt.casefold())
        metrics['thumbnail_word_count'] = len(thumb_words)
        metrics['thumbnail_duplicates_title'] = dup_title
        if len(thumb_words) > 3 or dup_title:
            failed_gates.append('gate_thumbnail_copy')
            reasons.append(
                f'Thumbnail Copy Gate failed: words={len(thumb_words)} (max 3), duplicates_title={dup_title}.'
            )

    # Gate 4: Isolated "Margin Rule:" Caption Pill (Shorts).
    if content_mode == 'short' and 'caption_chunks' in tele:
        chunks = [str(c).strip() for c in (tele.get('caption_chunks') or []) if str(c).strip()]
        has_isolated_mr = any(c.casefold() == 'margin rule:' for c in chunks)
        has_merged_mr = any(
            'margin rule' in c.casefold() and c.casefold() != 'margin rule:'
            for c in chunks
        )
        metrics['isolated_margin_rule_pill'] = has_isolated_mr and not has_merged_mr
        if not has_isolated_mr or has_merged_mr:
            failed_gates.append('gate4_margin_rule_pill')
            reasons.append(
                'Gate 4 failed: caption chunks must contain "Margin Rule:" as an isolated standalone chunk '
                f'(found={chunks[-6:]}).'
            )

    # Gate 5: Real Audio Breath Pauses, Continuous Ambient Floor (-45 <= dBFS <= -26), & Clean Trailing Silence.
    audio_stats = _analyze_audio_pauses(video_path, rms_threshold=pause_rms_threshold)
    metrics['audio'] = audio_stats
    if min_pauses_override is not None:
        req_pauses = min_pauses_override
    elif content_mode == 'short':
        req_pauses = 5
    else:
        dur_s = float(stream.get('duration_sec') or 0.0)
        req_pauses = 15 if dur_s >= 60.0 else min(15, max(4, round(dur_s / 5.0)))
    if not audio_stats.get('ok'):
        failed_gates.append('gate5_audio_stream')
        reasons.append(f"Gate 5 failed: {audio_stats.get('error', 'audio inspection failed')}.")
    else:
        if int(audio_stats['pause_count']) < req_pauses:
            failed_gates.append('gate5_breath_pauses')
            reasons.append(
                f"Gate 5 failed: found only {audio_stats['pause_count']} breath pauses "
                f"(280-650ms, RMS < {pause_rms_threshold}), required >= {req_pauses}."
            )
        min_pdb = audio_stats.get('min_pause_dbfs')
        max_pdb = audio_stats.get('max_pause_dbfs')
        if min_pdb is not None and (min_pdb < min_pause_dbfs or (max_pdb is not None and max_pdb > max_pause_dbfs)):
            failed_gates.append('gate5_continuous_audio_floor')
            reasons.append(
                f'Continuous Audio Floor Gate failed: mid-video pause RMS range [{min_pdb:.1f}, {max_pdb:.1f}] dBFS '
                f'outside [{min_pause_dbfs:.1f}, {max_pause_dbfs:.1f}] dBFS.'
            )
        if float(audio_stats['trailing_ms']) > max_trailing_silence_ms:
            failed_gates.append('gate5_trailing_silence')
            reasons.append(
                f"Gate 5 failed: trailing silence {audio_stats['trailing_ms']:.0f}ms exceeds "
                f"{max_trailing_silence_ms:.0f}ms limit."
            )
        video_dur_s = float(stream.get('video_duration_sec') or 0.0) or (frame_count / max(1.0, fps))
        audio_dur_s = float(stream.get('audio_duration_sec') or 0.0) or (float(audio_stats['total_ms']) / 1000.0)
        av_drift = abs(video_dur_s - audio_dur_s)
        metrics['video_duration_sec'] = round(video_dur_s, 3)
        metrics['audio_duration_sec'] = round(audio_dur_s, 3)
        metrics['av_sync_diff_sec'] = round(av_drift, 4)
        if audio_dur_s > 0.0 and av_drift > max_av_sync_drift_sec:
            failed_gates.append('gate6_av_sync')
            reasons.append(
                f'Gate 6 A/V Sync failed: video={video_dur_s:.3f}s vs audio={audio_dur_s:.3f}s '
                f'(drift {av_drift:.3f}s > {max_av_sync_drift_sec:.2f}s).'
            )

    # Gate 6: Format-Specific Geometry (Short exact loop seam vs Long-Form 3-act chapter transitions + thumbnail).
    if content_mode == 'short':
        f0, f_last = _decode_first_and_last_full_frames(video_path, w, h, stream['duration_sec'])
        if f0 is None or f_last is None:
            failed_gates.append('gate6_loop_decode')
            reasons.append('Gate 6 failed: could not decode Frame 0 and final Frame N-1 for loop check.')
        else:
            loop_diff = sum(ImageStat.Stat(ImageChops.difference(f0, f_last)).mean) / (3.0 * 255.0)
            metrics['loop_seam_diff'] = round(loop_diff, 5)
            if loop_diff > loop_diff_limit:
                failed_gates.append('gate6_loop_seam')
                reasons.append(
                    f'Gate 6 failed: Frame 0 vs final frame diff {loop_diff:.4f} exceeds {loop_diff_limit:.3f}.'
                )
    else:
        chapters = tele.get('chapters') or []
        if 'chapters' in tele:
            act_markers = {
                str(c.get('label') or '').split(':', 1)[0].strip()
                for c in chapters
                if isinstance(c, dict) and c.get('label')
            }
            metrics['chapters_count'] = len(chapters)
            metrics['act_markers'] = sorted(act_markers)
            if len(chapters) < 3:
                failed_gates.append('gate6_chapters')
                reasons.append(f'Gate 6 failed: expected >= 3 chapters spanning 3 acts, got {len(chapters)}.')
            else:
                for chap in chapters[1:]:
                    c_frame = max(1, min(frame_count - 1, round(float(chap.get('start_sec', 0.0)) * fps)))
                    near_diffs = [
                        d for fi, d in frame_diffs
                        if abs(fi - c_frame) <= 4
                        and not _is_near_planned_transition(fi, fps, transition_times, window_sec=0.25)
                    ]
                    if near_diffs and max(near_diffs) > spike_limit:
                        failed_gates.append('gate6_chapter_crossfade')
                        reasons.append(
                            f"Gate 6 failed: abrupt spike across chapter '{chap.get('label')}' "
                            f"near frame {c_frame} (diff={max(near_diffs):.2f} > {spike_limit:.2f})."
                        )
                        break

        if thumb_path is not None:
            tp = Path(thumb_path)
            if not tp.exists():
                failed_gates.append('gate6_thumbnail')
                reasons.append(f'Gate 6 failed: missing thumbnail PNG at {tp}.')
            else:
                with Image.open(tp) as th_img:
                    th_rgb = th_img.convert('RGB')
                    th_std = float(ImageStat.Stat(th_rgb.convert('L')).stddev[0])
                    metrics['thumbnail_size'] = th_rgb.size
                    metrics['thumbnail_std'] = round(th_std, 2)
                    if th_rgb.size not in ((1280, 720), (1920, 1080)):
                        failed_gates.append('gate6_thumbnail_size')
                        reasons.append(f'Gate 6 failed: invalid thumbnail size {th_rgb.size}.')
                    if th_std < min_thumb_std:
                        failed_gates.append('gate6_thumbnail_contrast')
                        reasons.append(
                            f'Gate 6 failed: thumbnail contrast std {th_std:.2f} < {min_thumb_std:.1f}.'
                        )

    out_filmstrip = ''
    if filmstrip_path is not None:
        generate_qa_filmstrip(
            video_path,
            filmstrip_path,
            content_mode=content_mode,
            chapters=tele.get('chapters') if isinstance(tele, dict) else None,
        )
        out_filmstrip = str(filmstrip_path)

    return QAGateResult(
        passed=(len(failed_gates) == 0),
        failed_gates=failed_gates,
        reasons=reasons,
        metrics=metrics,
        filmstrip_path=out_filmstrip,
    )


def run_gemini_vision_rule_learner(
    filmstrip_path: Path,
    *,
    content_mode: str = 'short',
    telemetry: dict[str, Any] | None = None,
    rules_path: Path = DEFAULT_LEARNED_RULES_PATH,
    sample: bool = False,
    model: str = GEMINI_MULTIMODAL_CHAIN[0],
    max_rules: int = AUTO_QA_RULES_CAP,
    thumb_paths: list[Path] | None = None,
) -> tuple[bool, list[str]]:
    """Send qa_filmstrip.png (+ optional thumbnail variants) + telemetry to Gemini Multimodal Vision and persist 2-3 deduped QA rules."""
    if sample or not os.environ.get('GEMINI_API_KEY'):
        return False, []
    filmstrip_path = Path(filmstrip_path)
    if not filmstrip_path.exists():
        return False, []

    current_rules = load_learned_edit_rules(rules_path, max_rules=max_rules)
    valid_thumbs = [str(p) for p in (thumb_paths or []) if Path(p).exists()]
    tele_summary = {
        'content_mode': content_mode,
        'title': (telemetry or {}).get('title', ''),
        'duration_sec': (telemetry or {}).get('duration_sec', 0),
        'caption_chunks_tail': ((telemetry or {}).get('caption_chunks') or [])[-8:],
        'chapters': ((telemetry or {}).get('chapters') or [])[:6],
        'thumbnail_variants_audited': len(valid_thumbs),
    }
    prompt = (
        'Act as an unforgiving Retention, Character & Motion Art Director inspecting a multi-frame filmstrip of a @marginofmath video.\n'
        'Audit Finley model-sheet consistency (round glasses, folded white collar, cobalt-blue tie, tapered #484847 tubular limbs, '
        'articulated white hands, natural joint motion), center_stage symmetry & zero text/head occlusion, caption horizontal centering, '
        'spoken-vs-chart data integrity, card readability, pacing rhythm, and viewer hook tension.\n'
        'Identify subtle weaknesses and return JSON with:\n'
        '{\n'
        '  "critique_summary": "1-2 sentences on observed weaknesses",\n'
        '  "new_rules": ["2 to 3 concrete, actionable, non-duplicate edit rules under 180 chars each"]\n'
        '}\n'
        'Never suggest watermark/subscribe begging/meta-labels ("THE MATH", "VERIFIED", "ACT 1") or breaking Warm Editorial Ivory.\n'
        f'Telemetry summary: {json.dumps(tele_summary, ensure_ascii=False)}\n'
        f'Already active rules (do NOT duplicate): {json.dumps(current_rules[:20], ensure_ascii=False)}'
    )
    try:
        resp = generate_vision_json(
            prompt,
            filmstrip_path,
            model=model,
            thinking_level='low',
            fallback_model=GEMINI_MULTIMODAL_CHAIN[1:],
            timeout_sec=75,
        )
    except Exception as exc:
        print(f'WARNING: Gemini Vision QA skipped due to API error ({type(exc).__name__}): {exc}', flush=True)
        return False, []
    raw_rules = resp.get('new_rules') or []
    if not isinstance(raw_rules, list):
        return False, []
    clean_rules = [str(r).strip() for r in raw_rules[:3] if str(r).strip()]
    scope = 'Shorts' if content_mode == 'short' else 'Weekly Landscape'
    return append_auto_learned_qa_rules(clean_rules, scope=scope, rules_path=rules_path, max_rules=max_rules)


def main(argv: list[str] | None = None) -> None:
    """CLI entrypoint for deterministic MP4 QA Gate (exits with code 1 on any failure)."""
    import argparse

    parser = argparse.ArgumentParser(description='Run @marginofmath deterministic MP4 QA Gate.')
    parser.add_argument('video', type=Path, help='Path to MP4 file to audit.')
    parser.add_argument('--telemetry', type=Path, default=None, help='Optional telemetry JSON path.')
    parser.add_argument('--mode', choices=['short', 'longform'], default='short', help='Video format mode.')
    parser.add_argument('--thumb', type=Path, default=None, help='Optional longform thumbnail PNG path.')
    parser.add_argument('--filmstrip', type=Path, default=None, help='Optional qa_filmstrip.png output path.')
    parser.add_argument('--vision', action='store_true', help='Also run Gemini Vision rule learner (non-sample).')
    args = parser.parse_args(argv)

    res = run_mp4_qa_gate(
        args.video,
        telemetry_path=args.telemetry,
        content_mode=args.mode,
        thumb_path=args.thumb,
        filmstrip_path=args.filmstrip,
    )
    print(json.dumps({
        'passed': res.passed,
        'failed_gates': res.failed_gates,
        'reasons': res.reasons,
        'metrics': res.metrics,
        'filmstrip_path': res.filmstrip_path,
    }, indent=2))
    if not res.passed:
        sys.exit(1)
    if args.vision and res.filmstrip_path:
        tele = json.loads(args.telemetry.read_text(encoding='utf-8')) if (args.telemetry and args.telemetry.exists()) else None
        run_gemini_vision_rule_learner(Path(res.filmstrip_path), content_mode=args.mode, telemetry=tele, sample=False)


if __name__ == '__main__':
    main()
