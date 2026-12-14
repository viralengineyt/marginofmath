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

from PIL import Image, ImageChops

from engine.agents.editor_agent import _iter_outro_frames, iter_short_frames
from engine.renderer.audio_mixer import (
    build_timed_audio_and_timeline,
    measure_trailing_silence_sec,
    split_spoken_sentences,
    synth_sentence_paced_audio,
)
from engine.renderer.closing import ensure_margin_rule_colon
from engine.renderer.compositor import (
    LOOP_TAIL_CLOSE_SEC,
    MIN_WORD_BRIDGE_GAP_SEC,
    _tick_money_text,
    build_debounced_speech_windows,
    render_frame,
    resolve_active_speech_state,
)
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


class TestNumberLocksSentencePausesAndMouthHolds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theme_cfg = yaml.safe_load(
            Path('config/themes/money_psychology/theme.yaml').read_text(encoding='utf-8')
        )

    def test_chart_numbers_lock_after_initial_entrance_and_no_transition_sliver(self):
        chart = {
            'side': 'right',
            'title': 'Cost per 100 g',
            'equations': ['$6 / 3 portions', '$10 / 4 portions'],
            'rows': [
                {'label': '300 g bag', 'value': '$2.00'},
                {'label': '400 g bag', 'value': '$2.50'},
            ],
        }
        # Capture all value text rendered into _draw_tabular/text via render_frame across 0.6s -> 15s
        drawn_texts: list[str] = []
        orig_text = Image.Image  # capture via compositor._tick_money_range
        from engine.renderer import compositor as comp_mod

        orig_tick_range = comp_mod._tick_money_range
        sampled_results: dict[float, list[str]] = {}

        def spy_tick_range(target_text: str, progress: float, start_ratio: float = 0.0) -> str:
            out = orig_tick_range(target_text, progress, start_ratio=start_ratio)
            drawn_texts.append(out)
            return out

        with patch.object(comp_mod, '_tick_money_range', side_effect=spy_tick_range):
            for t in (0.65, 5.10, 6.00, 10.10, 12.00, 15.20):
                drawn_texts.clear()
                render_frame(
                    self.theme_cfg, 'explainer', 'explaining_chart_right', 'Per 100 g math', '', False, round(t * 30),
                    shot_role='revelation', shot_time=t, shot_span=17.0, current_t=t,
                    chart=chart, chart_elapsed=t,
                )
                sampled_results[t] = list(drawn_texts)

        for t, vals in sampled_results.items():
            self.assertEqual(vals, ['$2.00', '$2.50'], f'Chart numbers changed/rewound at t={t}s: {vals}')

        # Verify choices ($6 / $10) also never rewind at 5s+ interrupts
        choice_results: dict[float, list[str]] = {}
        with patch.object(comp_mod, '_tick_money_range', side_effect=spy_tick_range):
            for t in (1.0, 5.10, 10.10, 15.10):
                drawn_texts.clear()
                render_frame(
                    self.theme_cfg, 'grocery_aisle', 'looking_right', 'Check the unit tag', '', False, round(t * 30),
                    shot_role='escalation', shot_time=t, shot_span=16.0, current_t=t,
                    choices=['300 g for $6', '400 g for $10'],
                )
                choice_results[t] = list(drawn_texts)
        for t, vals in choice_results.items():
            self.assertEqual(vals, [], f'Choice anchor numbers must never re-tick at t={t}s: {vals}')

        # Verify directional-paper-wipe transition draws no grey vertical sliver block on the right stage edge
        wipe_frame = render_frame(
            self.theme_cfg, 'thinking_pause', 'thinking', '', '', False, 526,
            shot_role='pause', shot_time=0.22, shot_span=0.6, current_t=17.55,
            shot_recipe='directional-paper-wipe',
        )
        # Sample right-edge transition strip (x=820..970, y=350..1150) — no dark grey/tan vertical sliver rectangle (#E6E2D5 border)
        right_strip = wipe_frame.crop((820, 350, 970, 1150))
        colors = set(right_strip.get_flattened_data() if hasattr(right_strip, 'get_flattened_data') else right_strip.getdata())
        has_sliver_fill = any(abs(r - 230) <= 4 and abs(g - 226) <= 4 and abs(b - 213) <= 4 for r, g, b in colors)
        self.assertFalse(has_sliver_fill, 'Unexpected vertical paper-wipe sliver artifact on pause transition')

    def test_sentence_level_pcm_pauses_and_margin_rule_colon(self):
        # Splitting occurs strictly at sentence boundaries [.!?], never mid-clause commas/em-dashes
        txt = "It's cold, right? Check two-fifty each—a markup. Margin Rule: price unit weight why"
        self.assertEqual(
            split_spoken_sentences(txt),
            ["It's cold, right?", 'Check two-fifty each—a markup.', 'Margin Rule: price unit weight why'],
        )
        self.assertEqual(ensure_margin_rule_colon('Margin Rule — check the bill'), 'Margin Rule: check the bill')

        with TemporaryDirectory() as tmp:
            work_dir = Path(tmp)
            sr = 24000
            synth_inputs: list[str] = []

            async def fake_synth(sentence, voice, rate, pitch, out_mp3):
                del voice, rate, pitch
                synth_inputs.append(sentence)
                words = sentence.split()
                t = 0.02
                marks = []
                spans = []
                for w in words:
                    dur = 0.20
                    spans.append((t, t + dur))
                    marks.append({'word': w, 'start': t, 'end': t + dur})
                    t += dur + 0.04
                _write_speech_wav(out_mp3, spans, total_sec=t + 0.03, sr=sr)
                return marks

            out_wav = work_dir / 'paced.wav'
            with patch('engine.renderer.audio_mixer._synth_tts', side_effect=fake_synth):
                marks, trim = synth_sentence_paced_audio(
                    'First sentence, still here. Second sentence ends now. Margin Rule: stay smart.',
                    out_wav,
                    voice='en-US-AndrewNeural',
                    rate='+0%',
                    pitch='+0Hz',
                    work_dir=work_dir,
                    prefix='test',
                    tempo=1.0,
                    sample_rate=str(sr),
                )

            self.assertEqual(len(synth_inputs), 3)
            self.assertEqual(trim, 0.0)
            # Sentence 1 -> Sentence 2 pause >= 320ms (360ms PCM silence inserted)
            s1_s2_gap = marks[4]['start'] - marks[3]['end']
            self.assertGreaterEqual(s1_s2_gap, 0.320, f'Expected >= 320ms inter-sentence gap, got {s1_s2_gap * 1000:.1f}ms')
            # Pre-"Margin Rule:" pause >= 420ms (460ms PCM silence inserted)
            s2_mr_gap = marks[8]['start'] - marks[7]['end']
            self.assertGreaterEqual(s2_mr_gap, 0.420, f'Expected >= 420ms pre-Margin-Rule gap, got {s2_mr_gap * 1000:.1f}ms')

            # Confirm actual zero-amplitude PCM silence sits in that gap
            with wave.open(str(out_wav), 'rb') as wf:
                pcm = array('h', wf.readframes(wf.getnframes()))
            mid0 = int((marks[3]['end'] + 0.08) * sr)
            mid1 = int((marks[4]['start'] - 0.08) * sr)
            self.assertEqual(max(abs(x) for x in pcm[mid0:mid1]), 0)

    def test_short_timeline_and_mouth_hold_closes_during_220ms_pauses_and_final_150ms_tail(self):
        self.assertEqual(MIN_WORD_BRIDGE_GAP_SEC, 0.140)
        self.assertEqual(LOOP_TAIL_CLOSE_SEC, 0.150)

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
                _write_speech_wav(out_mp3, spans, total_sec=t + 0.04, sr=sr)
                return marks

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
            self.assertGreaterEqual(max(esc_gaps), 0.320, f'Expected >= 320ms sentence pause in escalation, got {esc_gaps}')
            self.assertGreaterEqual(timed_beats[-1]['end'] - timed_beats[-1]['voice_end'], 0.440)
            self.assertLess(measure_trailing_silence_sec(work_dir / 'outro.wav', threshold_db=-38.0), 0.080)

        # Mouth-sync: <140ms bridged open; >=220ms inter-sentence pause & final 150ms tail strictly closed
        timings = [
            {'word': 'One', 'start': 0.10, 'end': 0.34},
            {'word': 'two.', 'start': 0.44, 'end': 0.70},   # 100ms (< 140ms) -> stays open
            {'word': 'Three', 'start': 1.08, 'end': 1.38},  # 380ms (>= 220ms) -> strictly closed
            {'word': 'why', 'start': 1.46, 'end': 1.98},    # extends near clip end 2.00s
        ]
        windows = build_debounced_speech_windows(timings)
        self.assertEqual(windows, [(0.10, 0.70), (1.08, 1.98)])
        self.assertTrue(resolve_active_speech_state(True, 0.01, 0.39, word_timings=timings)[0])
        self.assertEqual(resolve_active_speech_state(True, 0.80, 0.88, word_timings=timings), (False, 0.0))
        self.assertEqual(
            resolve_active_speech_state(True, 0.90, 1.90, word_timings=timings, clip_end_t=2.00),
            (False, 0.0),
        )

        # Render live Short & outro frames and confirm non-frozen motion + closed mouth during >= 220ms pause & final 150ms
        short_beats = [
            {
                'story_role': 'escalation',
                'scene': 'living_room_storm',
                'pose': 'explaining',
                'camera_motion': 'zoom_in',
                'spoken_text': 'One two. Three why',
                'badge_text': 'Mouth hold check',
                'pause_after_sec': 0.0,
                'start': 0.0,
                'end': 2.0,
                'voice_start': 0.10,
                'voice_end': 1.98,
                'word_timings': timings,
                'speech_windows': [(w['start'], w['end']) for w in timings],
                'caption_chunks': [],
                'rhythm_beats': [],
            }
        ]
        frames = list(iter_short_frames(self.theme_cfg, short_beats, 2.0))
        self.assertEqual(len(frames), 60)
        # Frames inside 380ms pause (idx=26 at t=0.867, idx=27 at t=0.900) keep animating continuously (not frozen)
        self.assertIsNotNone(ImageChops.difference(frames[26], frames[27]).getbbox())

        outro_frames = list(_iter_outro_frames(
            self.theme_cfg,
            short_beats[-1],
            frames[-1],
            frame_count=60,
            transition_sec=0.36,
            fps=30,
            spoken_text='Margin Rule: check why',
            marks=timings,
        ))
        self.assertEqual(len(outro_frames), 60)
        # Final 150ms of outro (t=1.90s, idx=57, centered finley ~ x=470..610, mouth_y ~ 940..1040) has 0 open-tongue pixels
        mouth_box = (470, 940, 610, 1050)
        tail_px = outro_frames[57].crop(mouth_box)
        tail_iter = tail_px.get_flattened_data() if hasattr(tail_px, 'get_flattened_data') else tail_px.getdata()
        self.assertEqual(sum(1 for r, g, b in tail_iter if r > 150 and (r - b) > 60), 0)


if __name__ == '__main__':
    unittest.main()
