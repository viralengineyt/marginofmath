from array import array
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import types
import unittest
from unittest.mock import patch
import wave

import yaml

for _mod in ('google', 'google.oauth2', 'google.oauth2.credentials', 'googleapiclient', 'googleapiclient.discovery', 'googleapiclient.http'):
    if _mod not in sys.modules:
        sys.modules[_mod] = types.ModuleType(_mod)
setattr(sys.modules['google.oauth2.credentials'], 'Credentials', object)
setattr(sys.modules['googleapiclient.discovery'], 'build', lambda *a, **kw: None)
setattr(sys.modules['googleapiclient.http'], 'MediaFileUpload', object)

from PIL import Image, ImageChops, ImageDraw

from engine.agents.editor_agent import _iter_outro_frames, _outro_chunks, iter_short_frames
from engine.renderer import compositor as comp_mod
from engine.renderer.audio_mixer import (
    _caption_chunks,
    build_timed_audio_and_timeline,
    measure_trailing_silence_sec,
    split_spoken_sentences,
    synth_sentence_paced_audio,
)
from engine.renderer.closing import ensure_margin_rule_colon
from engine.renderer.compositor import (
    LOOP_TAIL_CLOSE_SEC,
    MIN_WORD_BRIDGE_GAP_SEC,
    _draw_karaoke_caption,
    build_debounced_speech_windows,
    compute_finley_placement,
    render_frame,
    resolve_active_speech_state,
    resolve_spoken_row_sync,
)
from engine.renderer.design_tokens import shorts_safe_boxes
from engine.renderer.finley_rig import render_finley_rig
from main import SAMPLE_SCRIPT


def _write_speech_wav(
    wav_path: Path,
    word_spans: list[tuple[float, float]],
    *,
    total_sec: float,
    sr: int = 24000,
) -> None:
    n_samples = int(sr * total_sec)
    samples = array('h', [0] * n_samples)
    for t0, t1 in word_spans:
        for i in range(max(0, int(t0 * sr)), min(n_samples, int(t1 * sr))):
            samples[i] = int(12000 * math.sin(2.0 * math.pi * 340.0 * i / sr))
    with wave.open(str(wav_path), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(samples.tobytes())


class TestRenderPolishAudioAndSync(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theme_cfg = yaml.safe_load(
            Path('config/themes/money_psychology/theme.yaml').read_text(encoding='utf-8')
        )

    def test_smooth_finley_placement_pose_crossfade_and_non_blank_card_transitions(self):
        boxes = shorts_safe_boxes(self.theme_cfg)
        bounds = (boxes['header'][0], boxes['header'][2])
        chart = {
            'side': 'right',
            'title': 'Cost per 100 g',
            'rows': [{'label': '300 g bag', 'value': '$2.00'}, {'label': '400 g bag', 'value': '$2.50'}],
        }
        p_hook = compute_finley_placement(boxes['stage'], bounds, None, None, ['300 g for $6', '400 g for $10'], 'hook', True, 1.0)
        p_mid = compute_finley_placement(
            boxes['stage'], bounds, chart, None, None, 'revelation', False, 0.20,
            prev_placement=p_hook, move_duration=0.40,
        )
        p_end = compute_finley_placement(
            boxes['stage'], bounds, chart, None, None, 'revelation', False, 0.45,
            prev_placement=p_hook, move_duration=0.40,
        )
        self.assertGreater(p_hook[0], p_mid[0])
        self.assertGreater(p_mid[0], p_end[0])

        # Smooth 5-frame (0.16s) sprite alpha crossfade produces genuinely intermediate blended alpha frames
        rig_0 = render_finley_rig('explaining', 'thinking', 0.0, False, 10)
        rig_mid = render_finley_rig('explaining', 'thinking', 0.5, False, 10)
        rig_1 = render_finley_rig('explaining', 'thinking', 1.0, False, 10)
        self.assertIsNotNone(ImageChops.difference(rig_0, rig_mid).getbbox())
        self.assertIsNotNone(ImageChops.difference(rig_mid, rig_1).getbbox())

        # Beat 1 (choices) -> Beat 2 (thinking_pause) -> Beat 3 (chart): zero blank stage across transition
        beats = [
            {
                'story_role': 'escalation',
                'scene': 'grocery_aisle',
                'pose': 'looking_right',
                'camera_motion': 'steady',
                'spoken_text': 'Smaller bag or bigger bag.',
                'badge_text': 'Check the unit tag',
                'choices': ['300 g for $6', '400 g for $10'],
                'pause_after_sec': 0.0,
                'start': 0.0,
                'end': 1.0,
                'voice_start': 0.0,
                'voice_end': 0.9,
                'word_timings': [{'word': 'bag', 'start': 0.1, 'end': 0.5}],
                'speech_windows': [(0.1, 0.5)],
                'caption_chunks': [],
                'rhythm_beats': [],
            },
            {
                'story_role': 'pause',
                'scene': 'thinking_pause',
                'pose': 'thinking',
                'camera_motion': 'steady',
                'spoken_text': '',
                'badge_text': '',
                'pause_after_sec': 0.6,
                'start': 1.0,
                'end': 1.6,
                'voice_start': 1.0,
                'voice_end': 1.0,
                'word_timings': [],
                'speech_windows': [],
                'caption_chunks': [],
                'rhythm_beats': [],
            },
            {
                'story_role': 'revelation',
                'scene': 'explainer',
                'pose': 'explaining_chart_right',
                'camera_motion': 'steady',
                'spoken_text': 'Two dollars each.',
                'badge_text': 'Per 100 g math',
                'chart': chart,
                'pause_after_sec': 0.0,
                'start': 1.6,
                'end': 2.6,
                'voice_start': 1.65,
                'voice_end': 2.5,
                'word_timings': [{'word': 'Two', 'start': 1.65, 'end': 2.2}],
                'speech_windows': [(1.65, 2.2)],
                'caption_chunks': [],
                'rhythm_beats': [],
            },
        ]
        fps = int(self.theme_cfg['visuals']['fps'])
        frames = list(iter_short_frames(self.theme_cfg, beats, 2.6))
        self.assertEqual(len(frames), round(2.6 * fps))
        # During the middle of Beat 2 pause (t=1.30s), right-hand card column must NOT be pure uniform ivory!
        card_col_mid = frames[round(1.30 * fps)].crop((440, 320, 990, 960))
        lo, hi = card_col_mid.convert('L').getextrema()
        self.assertGreater(hi - lo, 25, f'Expected active card crossfade during pause transition, got blank canvas extrema={(lo, hi)}')

        # Adjacent frames in Beat 2 crossfade animate continuously rather than hard-snapping
        tx_idx = round(1.05 * fps)
        self.assertIsNotNone(ImageChops.difference(frames[tx_idx], frames[tx_idx + 1]).getbbox())

    def test_chart_numbers_lock_after_initial_entrance_and_speech_synced_rows(self):
        chart = {
            'side': 'right',
            'title': 'Cost per 100 g',
            'equations': ['$6 / 3 portions', '$10 / 4 portions'],
            'rows': [
                {'label': '300 g bag', 'value': '$2.00'},
                {'label': '400 g bag', 'value': '$2.50'},
            ],
        }
        row_texts = ['300 g bag $6 / 3 portions $2.00', '400 g bag $10 / 4 portions $2.50']
        word_timings = [
            {'word': 'Look', 'start': 18.0, 'end': 18.2},
            {'word': 'closely:', 'start': 18.2, 'end': 18.5},
            {'word': 'Three', 'start': 18.7, 'end': 19.0},
            {'word': 'hundred', 'start': 19.0, 'end': 19.3},
            {'word': 'grams', 'start': 19.3, 'end': 19.6},
            {'word': 'is', 'start': 20.0, 'end': 20.1},
            {'word': 'two', 'start': 20.2, 'end': 20.5},
            {'word': 'bucks.', 'start': 20.5, 'end': 20.9},
            {'word': 'Four-hundred-gram', 'start': 21.4, 'end': 21.9},
            {'word': 'bag', 'start': 21.9, 'end': 22.1},
            {'word': 'hits', 'start': 22.2, 'end': 22.4},
            {'word': 'two', 'start': 22.5, 'end': 22.7},
            {'word': 'dollars', 'start': 22.7, 'end': 23.0},
            {'word': 'fifty.', 'start': 23.0, 'end': 23.4},
        ]

        # At beat entry before Row 1 words ("Look closely:"), NEITHER row highlights prematurely!
        a0, d0, _ = resolve_spoken_row_sync(row_texts, word_timings, 18.3, shot_role='revelation')
        self.assertIsNone(a0)
        self.assertFalse(d0)
        # During Row 1 words ("Three hundred ... two bucks."), ONLY Row 0 highlights
        a1, _, _ = resolve_spoken_row_sync(row_texts, word_timings, 19.4, shot_role='revelation')
        self.assertEqual(a1, 0)
        # During Row 2 words ("Four-hundred-gram ... two dollars fifty."), highlight moves exclusively to Row 1
        a2, _, _ = resolve_spoken_row_sync(row_texts, word_timings, 21.8, shot_role='revelation')
        self.assertEqual(a2, 1)

        # In Beat 4 payoff, delta callout lights up right when delta phrase ("fifty cents") is spoken
        payoff_words = [
            {'word': 'Grabbing', 'start': 36.0, 'end': 36.3},
            {'word': 'bulk', 'start': 36.3, 'end': 36.6},
            {'word': 'adds', 'start': 37.0, 'end': 37.3},
            {'word': 'fifty', 'start': 37.3, 'end': 37.7},
            {'word': 'cents.', 'start': 37.7, 'end': 38.1},
        ]
        _, d_early, _ = resolve_spoken_row_sync(row_texts, payoff_words, 36.4, shot_role='payoff', delta_callout='+$0.50 / 100 g')
        a_delta, d_late, _ = resolve_spoken_row_sync(row_texts, payoff_words, 37.5, shot_role='payoff', delta_callout='+$0.50 / 100 g')
        self.assertFalse(d_early)
        self.assertTrue(d_late)
        self.assertIsNone(a_delta)

        # Numbers lock permanently once 0.55s initial entrance finishes (zero mid-scene rewinds)
        drawn_texts: list[str] = []
        orig_tick = comp_mod._tick_money_range

        def spy_tick(target_text: str, progress: float, start_ratio: float = 0.0) -> str:
            res = orig_tick(target_text, progress, start_ratio=start_ratio)
            drawn_texts.append(res)
            return res

        with patch.object(comp_mod, '_tick_money_range', side_effect=spy_tick):
            for t_off in (0.60, 5.10, 10.20, 15.30):
                drawn_texts.clear()
                render_frame(
                    self.theme_cfg, 'explainer', 'explaining_chart_right', 'Per 100 g math', '', False, round(t_off * 30),
                    shot_role='revelation', shot_time=t_off, shot_span=17.0, current_t=18.0 + t_off,
                    chart=chart, chart_elapsed=t_off, speech_word_timings=word_timings,
                )
                self.assertEqual(drawn_texts, ['$2.00', '$2.50'], f'Numbers rewound at t_off={t_off}: {drawn_texts}')

    def test_margin_rule_standalone_gold_pill_and_pcm_sentence_pauses(self):
        # Splitting isolates "Margin Rule:" and sentence ends [.!?] without mid-clause splits
        self.assertEqual(
            split_spoken_sentences("First, pause. Margin Rule: price unit weight, never the bag—why"),
            ['First, pause.', 'Margin Rule:', 'price unit weight, never the bag—why'],
        )
        self.assertEqual(ensure_margin_rule_colon('Margin Rule check totals'), 'Margin Rule: check totals')

        # Standalone "Margin Rule:" caption chunk in _outro_chunks & _caption_chunks (never "Margin Rule price")
        mr_marks = [
            {'word': 'Margin', 'start': 0.00, 'end': 0.35},
            {'word': 'Rule', 'start': 0.36, 'end': 0.65},   # provider omitted ':' -> restored cleanly
            {'word': 'price', 'start': 1.07, 'end': 1.35},
            {'word': 'the', 'start': 1.38, 'end': 1.55},
            {'word': 'unit', 'start': 1.58, 'end': 1.85},
            {'word': 'weight,', 'start': 1.88, 'end': 2.20},
        ]
        outro_ch = _outro_chunks(mr_marks, 'Margin Rule: price the unit weight,', 2.4)
        self.assertEqual([c['text'] for c in outro_ch], ['Margin Rule:', 'price the', 'unit weight,'])

        cap_ch = _caption_chunks('Margin Rule: price the unit weight,', mr_marks, 0.0, 0.0, 2.4)
        self.assertEqual(cap_ch[0]['text'], 'Margin Rule:')

        # Verify _draw_karaoke_caption renders standalone "Margin Rule:" pill in brand gold #E0A938
        canvas = Image.new('RGB', (1080, 1920), (250, 249, 245))
        boxes = shorts_safe_boxes(self.theme_cfg)
        _draw_karaoke_caption(ImageDraw.Draw(canvas), self.theme_cfg, 'Margin Rule:', mr_marks[:2], 0.1, boxes['caption'])
        crop = canvas.crop(boxes['caption'])
        pxs = crop.get_flattened_data() if hasattr(crop, 'get_flattened_data') else crop.getdata()
        gold_px = sum(1 for r, g, b in pxs if abs(r - 224) <= 10 and abs(g - 169) <= 10 and abs(b - 56) <= 10)
        self.assertGreater(gold_px, 300)

        # Sentence-level synthesis inserts >= 320ms silence between sentences, 420ms after Margin Rule:, 440ms before
        with TemporaryDirectory() as tmp:
            work_dir = Path(tmp)
            sr = 24000

            async def fake_synth(sentence, voice, rate, pitch, out_mp3):
                del voice, rate, pitch
                words = sentence.split()
                t = 0.02
                marks = []
                spans = []
                for w in words:
                    dur = max(0.18, min(0.32, 0.036 * len(w) + 0.14))
                    spans.append((t, t + dur))
                    marks.append({'word': w, 'start': t, 'end': t + dur})
                    t += dur + 0.05
                _write_speech_wav(out_mp3, spans, total_sec=t + 0.03, sr=sr)
                return marks

            out_wav = work_dir / 'mr_paced.wav'
            with patch('engine.renderer.audio_mixer._synth_tts', side_effect=fake_synth):
                marks, _ = synth_sentence_paced_audio(
                    'Sentence one ends. Margin Rule: keep cash.',
                    out_wav,
                    voice='en-US-AndrewNeural',
                    rate='+0%',
                    pitch='+0Hz',
                    work_dir=work_dir,
                    prefix='mr',
                    tempo=1.0,
                    sample_rate=str(sr),
                )
            # "Sentence one ends." (0,1,2) -> 440ms gap -> "Margin Rule:" (3,4) -> 420ms gap -> "keep cash." (5,6)
            self.assertGreaterEqual(marks[3]['start'] - marks[2]['end'], 0.420)
            self.assertGreaterEqual(marks[5]['start'] - marks[4]['end'], 0.400)
            self.assertEqual(marks[4]['word'], 'Rule:')

            # Full Short timeline lands inside 45-55s with < 80ms trailing loop silence & isolated Margin Rule: chunk
            cfg = {
                **self.theme_cfg,
                'audio': {
                    **self.theme_cfg['audio'],
                    'sample_rate': str(sr),
                    'hook_max_sec': self.theme_cfg['audio']['story_hook_max_sec'],
                },
                'outro': {**self.theme_cfg['outro'], 'spoken_text': SAMPLE_SCRIPT['margin_rule']},
            }
            out_aac = work_dir / 'mix.m4a'
            with patch('engine.renderer.audio_mixer._synth_tts', side_effect=fake_synth):
                total_dur, timed_beats = build_timed_audio_and_timeline(
                    list(SAMPLE_SCRIPT['beats']), cfg, work_dir, out_aac,
                )
            self.assertTrue(45.0 <= total_dur <= 55.0, f'Expected 45-55s Short duration, got {total_dur:.2f}s')
            esc_marks = timed_beats[1]['word_timings']
            esc_gaps = [esc_marks[i + 1]['start'] - esc_marks[i]['end'] for i in range(len(esc_marks) - 1)]
            self.assertGreaterEqual(max(esc_gaps), 0.320)
            self.assertGreaterEqual(timed_beats[-1]['end'] - timed_beats[-1]['voice_end'], 0.430)
            self.assertLess(measure_trailing_silence_sec(work_dir / 'outro.wav', threshold_db=-38.0), 0.080)

        # Mouth sync: bridges <140ms, closes >=220ms and final 150ms tail
        self.assertEqual(MIN_WORD_BRIDGE_GAP_SEC, 0.140)
        self.assertEqual(LOOP_TAIL_CLOSE_SEC, 0.150)
        w_sync = [
            {'word': 'One', 'start': 0.10, 'end': 0.32},
            {'word': 'two.', 'start': 0.42, 'end': 0.68},
            {'word': 'Three', 'start': 1.05, 'end': 1.40},
        ]
        self.assertEqual(build_debounced_speech_windows(w_sync), [(0.10, 0.68), (1.05, 1.40)])
        self.assertTrue(resolve_active_speech_state(True, 0.01, 0.37, word_timings=w_sync)[0])
        self.assertEqual(resolve_active_speech_state(True, 0.90, 0.85, word_timings=w_sync), (False, 0.0))
        self.assertEqual(resolve_active_speech_state(True, 0.90, 1.40, word_timings=w_sync, clip_end_t=1.50), (False, 0.0))


if __name__ == '__main__':
    unittest.main()
