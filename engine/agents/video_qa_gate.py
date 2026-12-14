"""Permanent dual-format MP4 pixel/audio QA gate and Gemini Multimodal Vision self-upgrading rule learner."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
import os
from pathlib import Path
import re
import struct
import subprocess
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageStat

from engine.agents.strategy_store import (
    AUTO_QA_RULES_CAP,
    DEFAULT_LEARNED_RULES_PATH,
    append_auto_learned_qa_rules,
    load_learned_edit_rules,
)
from engine.llm_client import GEMINI_MULTIMODAL_CHAIN, generate_vision_json
from engine.renderer.design_tokens import ffmpeg_bin, load_mono_font, load_sans_font


@dataclass
class QAGateResult:
    passed: bool
    failed_gates: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    filmstrip_path: str = ''


def probe_video_stream(video_path: Path) -> dict[str, Any]:
    """Read width, height, fps, and duration directly from FFmpeg stream headers."""
    ff = ffmpeg_bin()
    proc = subprocess.run([ff, '-i', str(video_path)], capture_output=True, text=True, check=False)
    info = proc.stderr or ''
    width, height = 0, 0
    fps = 30.0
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
    return {'width': width, 'height': height, 'fps': fps, 'duration_sec': duration_sec}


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
    rms_threshold: float = 0.005,
    min_pause_ms: int = 280,
    max_pause_ms: int = 650,
) -> dict[str, Any]:
    """Extract 16kHz mono PCM from rendered MP4 and locate breath-pause runs + trailing silence."""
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
    pauses: list[tuple[int, int, int]] = []
    run_start_idx: int | None = None
    for idx, val in enumerate(rms_vals):
        if val < rms_threshold:
            if run_start_idx is None:
                run_start_idx = idx
        elif run_start_idx is not None:
            start_ms = run_start_idx * 10
            end_ms = idx * 10
            dur_ms = end_ms - start_ms
            if start_ms > 50 and min_pause_ms <= dur_ms <= max_pause_ms:
                pauses.append((start_ms, end_ms, dur_ms))
            run_start_idx = None

    trailing_ms = 0.0
    if run_start_idx is not None:
        trailing_ms = float(total_ms - run_start_idx * 10)

    return {
        'ok': True,
        'total_ms': float(total_ms),
        'pause_count': len(pauses),
        'pauses_ms': pauses[:32],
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


def run_mp4_qa_gate(
    video_path: Path,
    telemetry_path: Path | dict[str, Any] | None = None,
    content_mode: str = 'short',
    thumb_path: Path | None = None,
    *,
    filmstrip_path: Path | None = None,
    min_stage_std: float = 8.0,
    spike_ratio_limit: float = 3.5,
    pause_rms_threshold: float = 0.005,
    max_trailing_silence_ms: float = 320.0,
    loop_diff_limit: float = 0.025,
    min_thumb_std: float = 28.0,
    strict_resolution: bool = True,
    min_pauses_override: int | None = None,
    min_diff_spike_abs: float = 6.0,
) -> QAGateResult:
    """Audit EVERY rendered MP4 frame + PCM waveform + telemetry against Gates 1-6."""
    video_path = Path(video_path)
    failed_gates: list[str] = []
    reasons: list[str] = []
    metrics: dict[str, Any] = {'content_mode': content_mode, 'video_path': str(video_path)}

    if not video_path.exists() or video_path.stat().st_size < 512:
        return QAGateResult(
            passed=False,
            failed_gates=['stream'],
            reasons=[f'Missing or empty video file: {video_path}'],
            metrics=metrics,
        )

    stream = probe_video_stream(video_path)
    w, h = int(stream['width']), int(stream['height'])
    fps = float(stream['fps'] or (30.0 if content_mode == 'short' else 24.0))
    metrics.update({'width': w, 'height': h, 'fps': fps, 'duration_sec': round(stream['duration_sec'], 3)})

    expected_w, expected_h = (1080, 1920) if content_mode == 'short' else (1920, 1080)
    if strict_resolution and (w != expected_w or h != expected_h):
        failed_gates.append('gate6_resolution')
        reasons.append(f'Expected {expected_w}x{expected_h} for {content_mode}, got {w}x{h}.')

    # Decode EVERY frame 0..N-1 cleanly via proportional area scale (preserving all stage bands & spatial variance).
    aw, ah = (360, 640) if h > w else (480, 270)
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
    min_std = float('inf')
    min_std_frame = -1
    frame_diffs: list[tuple[int, float]] = []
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

    # Gate 2: Zero sudden teleport / double-arm single-frame spikes across all frames.
    sorted_diffs = sorted(d for _, d in frame_diffs)
    p95_diff = sorted_diffs[int(0.95 * (len(sorted_diffs) - 1))] if sorted_diffs else 0.0
    max_frame_idx, max_diff = max(frame_diffs, key=lambda x: x[1], default=(0, 0.0))
    spike_limit = max(min_diff_spike_abs, spike_ratio_limit * p95_diff)
    metrics['p95_frame_diff_rms'] = round(p95_diff, 3)
    metrics['max_frame_diff_rms'] = round(max_diff, 3)
    metrics['max_frame_diff_idx'] = max_frame_idx
    metrics['diff_spike_ratio'] = round(max_diff / max(1e-6, p95_diff), 3)
    if max_diff > spike_limit:
        failed_gates.append('gate2_motion_spike')
        reasons.append(
            f'Gate 2 failed: sudden jump at frame {max_frame_idx} (t={max_frame_idx / fps:.2f}s) '
            f'RMS diff={max_diff:.2f} exceeds {spike_ratio_limit:.1f}x p95 ({p95_diff:.2f}).'
        )

    # Load telemetry dict/path if supplied.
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

    # Gate 3: Left-Stage Inward Pointing Rule.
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

    # Gate 5: Real Audio Breath Pauses & Clean Trailing Silence.
    audio_stats = _analyze_audio_pauses(video_path, rms_threshold=pause_rms_threshold)
    metrics['audio'] = audio_stats
    req_pauses = min_pauses_override if min_pauses_override is not None else (5 if content_mode == 'short' else 15)
    if not audio_stats.get('ok'):
        failed_gates.append('gate5_audio_stream')
        reasons.append(f"Gate 5 failed: {audio_stats.get('error', 'audio inspection failed')}.")
    else:
        if int(audio_stats['pause_count']) < req_pauses:
            failed_gates.append('gate5_breath_pauses')
            reasons.append(
                f"Gate 5 failed: found only {audio_stats['pause_count']} silent breath pauses "
                f"(280-650ms, RMS < {pause_rms_threshold}), required >= {req_pauses}."
            )
        if float(audio_stats['trailing_ms']) > max_trailing_silence_ms:
            failed_gates.append('gate5_trailing_silence')
            reasons.append(
                f"Gate 5 failed: trailing silence {audio_stats['trailing_ms']:.0f}ms exceeds "
                f"{max_trailing_silence_ms:.0f}ms limit."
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
                    near_diffs = [d for fi, d in frame_diffs if abs(fi - c_frame) <= 4]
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
) -> tuple[bool, list[str]]:
    """Send qa_filmstrip.png + telemetry to Gemini Multimodal Vision and persist 2-3 deduped QA rules."""
    if sample or not os.environ.get('GEMINI_API_KEY'):
        return False, []
    filmstrip_path = Path(filmstrip_path)
    if not filmstrip_path.exists():
        return False, []

    current_rules = load_learned_edit_rules(rules_path, max_rules=max_rules)
    tele_summary = {
        'content_mode': content_mode,
        'title': (telemetry or {}).get('title', ''),
        'duration_sec': (telemetry or {}).get('duration_sec', 0),
        'caption_chunks_tail': ((telemetry or {}).get('caption_chunks') or [])[-8:],
        'chapters': ((telemetry or {}).get('chapters') or [])[:6],
    }
    prompt = (
        'Act as an unforgiving Retention & Motion Editor inspecting a multi-frame filmstrip of a @marginofmath video.\n'
        'Audit visual hierarchy, card readability, character gaze/pointing alignment, pacing rhythm, typography contrast, '
        'and viewer hook tension.\n'
        'Identify subtle weaknesses and return JSON with:\n'
        '{\n'
        '  "critique_summary": "1-2 sentences on observed weaknesses",\n'
        '  "new_rules": ["2 to 3 concrete, actionable, non-duplicate edit rules under 180 chars each"]\n'
        '}\n'
        'Never suggest watermark/subscribe begging/meta-labels ("THE MATH", "VERIFIED", "ACT 1") or breaking Warm Editorial Ivory.\n'
        f'Telemetry summary: {json.dumps(tele_summary, ensure_ascii=False)}\n'
        f'Already active rules (do NOT duplicate): {json.dumps(current_rules[:20], ensure_ascii=False)}'
    )
    resp = generate_vision_json(prompt, filmstrip_path, model=model, thinking_level='low', timeout_sec=75)
    raw_rules = resp.get('new_rules') or []
    if not isinstance(raw_rules, list):
        return False, []
    clean_rules = [str(r).strip() for r in raw_rules[:3] if str(r).strip()]
    scope = 'Shorts' if content_mode == 'short' else 'Weekly Landscape'
    return append_auto_learned_qa_rules(clean_rules, scope=scope, rules_path=rules_path, max_rules=max_rules)
