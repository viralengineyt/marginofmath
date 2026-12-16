import asyncio
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
from unittest.mock import patch

from PIL import Image, ImageDraw

from engine import llm_client, open_llm
from engine.agents.video_qa_gate import run_mp4_qa_gate
from engine.renderer import audio_mixer
from engine.renderer.charts import extract_chart_hero_metric
from engine.renderer.compositor import (
    SCENE_CROSS_DISSOLVE_FRAMES,
    FrameByteCache,
    blend_cross_dissolve,
    build_libx264_encode_args,
    compute_scene_cross_dissolve_alpha,
    log_render_progress,
    render_frame_bytes,
)
from engine.weekly_episode import (
    _auto_repair_longform_episode,
    align_spoken_vs_chart_metrics,
    validate_longform_episode,
)
from tests.test_video_qa_gate_and_art_director import _draw_clean_short_frame, _synth_mp4


def test_align_spoken_vs_chart_metrics_prevents_mismatch():
    scenes = [
        {
            'heading': 'Hidden Fee Drag',
            'evidence': '$16.50 monthly fee',
            'spoken_text': 'A quiet 15% surcharge eats your groceries every month.',
            'chart_type': 'versus_dossier',
        },
        {
            'heading': 'Dollar Trap',
            'evidence': '$16.50 vs $4.00',
            'spoken_text': 'You pay $16.50 at checkout when the base rate was four.',
            'chart_type': 'donut_ring_breakdown',
        },
        {
            'heading': 'Prebuilt Chart',
            'evidence': '$240 gap',
            'spoken_text': 'That single fee costs $240 per year.',
            'chart': {
                'chart_type': 'fee_waterfall_chart',
                'steps': [
                    {'label': 'Start', 'delta': 1000.0, 'kind': 'start'},
                    {'label': 'Fee', 'delta': -99.0, 'kind': 'drop'},
                ],
            },
        },
    ]

    aligned = align_spoken_vs_chart_metrics(scenes)
    assert aligned[0]['chart_hero_metric'] == '15%'
    assert extract_chart_hero_metric(aligned[0]['chart']) == '15%'

    assert aligned[1]['chart_hero_metric'] == '$16.50'
    assert extract_chart_hero_metric(aligned[1]['chart']) == '$16.50'

    assert aligned[2]['chart_hero_metric'] == '$240'
    assert extract_chart_hero_metric(aligned[2]['chart']) == '$240'


def test_video_qa_gate_exempts_planned_scene_and_chapter_boundaries():
    with TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        fps = 60
        num_frames = 180  # 3.0s
        pauses = [(300, 620), (1400, 1720)]

        def _drawer_with_boundary_jump(idx: int, total: int, w: int, h: int) -> Image.Image:
            im = _draw_clean_short_frame(idx, total, w, h)
            # Inject a sharp visual scene/chapter cut at t=1.50s (frame 90)
            if idx >= 90:
                draw = ImageDraw.Draw(im)
                draw.rectangle((40, 200, w - 40, h - 300), fill='#1B6B63')
                draw.rectangle((80, 260, w - 80, h - 360), fill='#FAF9F5')
            return im

        mp4 = _synth_mp4(
            tmp_dir / 'boundary.mp4',
            width=1920,
            height=1080,
            fps=fps,
            num_frames=num_frames,
            frame_drawer=_drawer_with_boundary_jump,
            pause_intervals_ms=pauses,
            tail_silence_ms=80,
        )
        thumb = tmp_dir / 'thumb.png'
        thumb_im = Image.new('RGB', (1280, 720), '#FAF9F5')
        ImageDraw.Draw(thumb_im).rectangle((100, 100, 1180, 620), fill='#1B6B63')
        thumb_im.save(thumb)

        # Without planned boundary timestamps, Gate 2 & Gate 6 catch the jump at frame 90 (t=1.50s).
        tele_no_boundary = {
            'width': 1920,
            'height': 1080,
            'chapters': [
                {'label': 'Act I: Hook', 'start_sec': 0.0},
                {'label': 'Act II: Math', 'start_sec': 0.5},
                {'label': 'Act III: Rule', 'start_sec': 2.5},
            ],
        }
        res_unexempt = run_mp4_qa_gate(
            mp4, telemetry_path=tele_no_boundary, content_mode='longform',
            thumb_path=thumb, min_pauses_override=2,
        )
        assert 'gate2_motion_spike' in res_unexempt.failed_gates

        # With planned transition at t=1.50s (+-0.25s), both Gate 2 and Gate 6 exempt the cut.
        tele_with_boundary = {
            'width': 1920,
            'height': 1080,
            'scene_transition_times': [1.5],
            'chapters': [
                {'label': 'Act I: Hook', 'start_sec': 0.0},
                {'label': 'Act II: Math', 'start_sec': 1.5},
                {'label': 'Act III: Rule', 'start_sec': 2.5},
            ],
        }
        res_exempt = run_mp4_qa_gate(
            mp4, telemetry_path=tele_with_boundary, content_mode='longform',
            thumb_path=thumb, min_pauses_override=2,
        )
        assert 'gate2_motion_spike' not in res_exempt.failed_gates
        assert 'gate6_chapter_crossfade' not in res_exempt.failed_gates


def test_compositor_frame_byte_cache_encoding_and_cross_dissolve():
    cache = FrameByteCache()
    calls = {'n': 0}

    def _fake_render(*args, **kwargs):
        calls['n'] += 1
        return Image.new('RGB', (32, 32), '#FAF9F5')

    with patch('engine.renderer.compositor.render_frame', side_effect=_fake_render):
        b1 = render_frame_bytes(frame_cache=cache, state_key=('scene0', 'hold'))
        b2 = render_frame_bytes(frame_cache=cache, state_key=('scene0', 'hold'))
        b3 = render_frame_bytes(frame_cache=cache, state_key=('scene0', 'next'))

    assert calls['n'] == 2
    assert cache.hits == 1
    assert cache.misses == 2
    assert b1 == b2
    assert len(b1) == 32 * 32 * 3
    assert b3 == b1

    args_60 = build_libx264_encode_args(60)
    assert '-preset' in args_60 and args_60[args_60.index('-preset') + 1] == 'veryfast'
    assert '-crf' in args_60 and args_60[args_60.index('-crf') + 1] == '20'
    assert '-tune' in args_60 and args_60[args_60.index('-tune') + 1] == 'animation'

    assert SCENE_CROSS_DISSOLVE_FRAMES == 8
    assert 0.0 < compute_scene_cross_dissolve_alpha(0) < compute_scene_cross_dissolve_alpha(4) < 1.0
    assert compute_scene_cross_dissolve_alpha(8) == 1.0
    blended = blend_cross_dissolve(
        Image.new('RGB', (8, 8), (0, 0, 0)),
        Image.new('RGB', (8, 8), (200, 200, 200)),
        0.5,
    )
    assert blended.getpixel((0, 0)) == (100, 100, 100)


def test_longform_min_length_check_and_fast_ci_routing(monkeypatch, tmp_path: Path):
    plan = {
        'duration_tier': 'extended_7_9m',
        'is_pilot': False,
        'duration_sec': [420, 540],
        'target_mid_sec': 480,
        'word_count': [1050, 1450],
        'scene_count': [10, 22],  # even with looser plan min_sc=10, >=12 scenes & >=950 words enforced
        'min_stages': 3,
        'stages': ['setup_and_trap', 'math_simulation', 'edge_cases_and_rule'],
        'topic': {'id': 'test-topic', 'title': 'The $400 Fee Trap'},
    }
    short_ep = {
        'title': 'The $400 Fee Trap Nobody Notices',
        'description': 'A real-dollar breakdown of hidden fees that cost $400 a year.',
        'tags': ['money math', 'fees'],
        'scenes': [
            {'stage': 'setup_and_trap', 'heading': f'Scene {i}', 'evidence': f'${100 + i}', 'spoken_text': 'You lose $400.'}
            for i in range(10)
        ],
    }
    err = validate_longform_episode(short_ep, plan, [])
    assert err != ''

    if 'googleapiclient' not in sys.modules:
        ga = ModuleType('googleapiclient')
        gd = ModuleType('googleapiclient.discovery')
        gd.build = lambda *a, **kw: None
        ge = ModuleType('googleapiclient.errors')
        ge.HttpError = Exception
        gm = ModuleType('googleapiclient.http')
        gm.MediaFileUpload = object
        monkeypatch.setitem(sys.modules, 'googleapiclient', ga)
        monkeypatch.setitem(sys.modules, 'googleapiclient.discovery', gd)
        monkeypatch.setitem(sys.modules, 'googleapiclient.errors', ge)
        monkeypatch.setitem(sys.modules, 'googleapiclient.http', gm)

    repaired = _auto_repair_longform_episode(short_ep, plan)
    assert len(repaired['scenes']) >= 12
    assert sum(len(s['spoken_text'].split()) for s in repaired['scenes']) >= 950

    assert llm_client.GEMINI_MULTIMODAL_CHAIN[0] == 'gemini-3-flash'
    assert 'gemini-4-hydrogen' not in llm_client.GEMINI_MULTIMODAL_CHAIN
    default_open = open_llm.load_open_chains(Path('nonexistent_models.yaml'))['reasoning']
    assert not any(e['provider'] == 'github' and e['model'] == 'meta/llama-3.3-70b-instruct' for e in default_open)

    # Verify GITHUB_ACTIONS=true uses gTTS directly without calling edge_tts
    monkeypatch.setenv('GITHUB_ACTIONS', 'true')
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)
    out_mp3 = tmp_path / 'ci.mp3'

    def _fake_gtts(text: str, target: Path, atempo: float = 1.12) -> None:
        target.write_bytes(b'\xff\xfb\x90\x00' * 400)

    with (
        patch('engine.renderer.audio_mixer._synth_gtts_with_atempo', side_effect=_fake_gtts) as mock_gtts,
        patch('engine.renderer.audio_mixer.edge_tts.Communicate') as mock_edge,
    ):
        boundaries = asyncio.run(
            audio_mixer._synth_tts('Hello CI', 'en-US-AndrewMultilingualNeural', '+0%', '+0Hz', out_mp3)
        )
    assert boundaries == []
    assert mock_gtts.call_count == 1
    assert mock_edge.call_count == 0


def test_gtts_timeout_recovers_via_espeak_ng_fallback(monkeypatch, tmp_path: Path, capsys):
    import concurrent.futures
    import subprocess
    import time

    monkeypatch.setenv('GITHUB_ACTIONS', 'true')
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)
    out_mp3 = tmp_path / 'timeout_fallback.mp3'

    class _HangingGTTS:
        def __init__(self, text, lang='en'):
            pass

        def save(self, path):
            time.sleep(5.0)

    espeak_cmds: list[list[str]] = []

    def _fake_subproc_run(cmd, **kwargs):
        espeak_cmds.append(list(cmd))
        if cmd[0] == 'espeak-ng':
            Path(cmd[2]).write_bytes(b'RIFF' + b'\x00' * 1200)
        else:
            Path(cmd[-1]).write_bytes(b'\xff\xfb\x90\x00' * 400)
        return subprocess.CompletedProcess(cmd, 0)

    # Patch ThreadPoolExecutor future.result to raise TimeoutError immediately without waiting 20s
    orig_submit = concurrent.futures.ThreadPoolExecutor.submit

    class _TimeoutFuture:
        def result(self, timeout=None):
            raise concurrent.futures.TimeoutError('gTTS hung > 20s')

    fake_gtts_mod = ModuleType('gtts')
    fake_gtts_mod.gTTS = _HangingGTTS
    monkeypatch.setitem(sys.modules, 'gtts', fake_gtts_mod)

    with (
        patch.object(concurrent.futures.ThreadPoolExecutor, 'submit', return_value=_TimeoutFuture()),
        patch('engine.renderer.audio_mixer.subprocess.run', side_effect=_fake_subproc_run),
    ):
        boundaries = asyncio.run(
            audio_mixer._synth_tts('Test timeout', 'en-US-AndrewMultilingualNeural', '+0%', '+0Hz', out_mp3)
        )

    assert boundaries == []
    assert out_mp3.exists() and out_mp3.stat().st_size > 1024
    assert any(cmd[0] == 'espeak-ng' for cmd in espeak_cmds)

    log_render_progress(900, 1800)
    captured = capsys.readouterr().out
    assert '[Render] Encoded 900/1800 frames (50%)' in captured
