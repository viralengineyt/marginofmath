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

from PIL import ImageChops

from engine.renderer.audio_mixer import (
    build_timed_audio_and_timeline,
    measure_trailing_silence_sec,
    trim_and_pace_segment,
)
from engine.renderer.compositor import render_frame, resolve_active_speech_state
from engine.renderer.finley_rig import render_finley_rig
from main import SAMPLE_SCRIPT


def _load_theme_cfg() -> dict:
    return yaml.safe_load(Path('config/themes/money_psychology/theme.yaml').read_text(encoding='utf-8'))


def _write_synthetic_speech(wav_path: Path, word_spans: list[tuple[float, float]], *, total_sec: float, sr: int = 24000) -> None:
    samples = array('h', [0] * int(sr * total_sec))
    for t0, t1 in word_spans:
        for i in range(max(0, int(t0 * sr)), min(len(samples), int(t1 * sr))):
            samples[i] = int(12000 * math.sin(2.0 * math.pi * 340.0 * i / sr))
    with wave.open(str(wav_path), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(samples.tobytes())


class TestClausePausesAndMouthSync(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theme_cfg = _load_theme_cfg()

    def test_clause_sentence_reveal_and_landing_pauses_in_audio_timings(self):
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            src_wav = tmp_dir / 'clauses.wav'
            sr = 24000
            # Simulate tight TTS output with 50ms gaps after comma, sentence, pre-reveal lead-in, and before closing line
            words = [
                ('First,', 0.05, 0.35),
                ('grab', 0.40, 0.65),
                ('coffee.', 0.70, 1.00),
                ('Total', 1.05, 1.30),
                ('hits', 1.35, 1.60),
                ('$44', 1.65, 2.00),
                ('today.', 2.05, 2.35),
                ('Rule:', 2.40, 2.75),
                ('wait.', 2.80, 3.10),
            ]
            _write_synthetic_speech(src_wav, [(s, e) for _, s, e in words], total_sec=3.30, sr=sr)
            raw_marks = [{'word': w, 'start': s, 'end': e} for w, s, e in words]
            spoken = ' '.join(w for w, _, _ in words)

            out_wav = tmp_dir / 'clauses_paced.wav'
            adj_marks, _ = trim_and_pace_segment(
                src_wav,
                out_wav,
                raw_marks,
                lead_pad=0.02,
                tail_pad=0.08,
                max_breath_sec=0.11,
                tempo=1.06,
                sample_rate=str(sr),
                spoken_text=spoken,
                clause_pauses=True,
                landing_pause_before_last_sentence_sec=0.50,
            )

            comma_gap = adj_marks[1]['start'] - adj_marks[0]['end']
            sentence_gap = adj_marks[3]['start'] - adj_marks[2]['end']
            reveal_gap = adj_marks[5]['start'] - adj_marks[4]['end']
            landing_gap = adj_marks[7]['start'] - adj_marks[6]['end']

            self.assertTrue(0.24 <= comma_gap <= 0.32, f'Expected 240-320ms comma pause, got {comma_gap * 1000:.1f}ms')
            self.assertTrue(0.36 <= sentence_gap <= 0.46, f'Expected 360-460ms sentence pause, got {sentence_gap * 1000:.1f}ms')
            self.assertTrue(0.36 <= reveal_gap <= 0.46, f'Expected 360-460ms pre-number reveal pause, got {reveal_gap * 1000:.1f}ms')
            self.assertTrue(0.45 <= landing_gap <= 0.55, f'Expected 450-550ms landing pause, got {landing_gap * 1000:.1f}ms')

    def test_short_timeline_preserves_inter_sentence_pauses_45_55s_and_80ms_loop_tail(self):
        with TemporaryDirectory() as tmp:
            work_dir = Path(tmp)
            sr = 24000

            async def fake_synth(text, voice, rate, pitch, out_mp3):
                del voice, rate, pitch
                tokens = text.split()
                t = 0.03
                marks = []
                spans = []
                for w in tokens:
                    dur = max(0.18, min(0.32, 0.035 * len(w) + 0.13))
                    spans.append((t, t + dur))
                    marks.append({'word': w, 'start': t, 'end': t + dur})
                    t += dur + 0.04
                _write_synthetic_speech(out_mp3, spans, total_sec=t + 0.10, sr=sr)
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
            esc_windows = timed_beats[1]['speech_windows']
            esc_gaps = [esc_windows[k + 1][0] - esc_windows[k][1] for k in range(len(esc_windows) - 1)]
            self.assertTrue(
                any(g >= 0.24 for g in esc_gaps),
                f'Expected >= 240ms clause/sentence pauses inside escalation, got max={max(esc_gaps, default=0):.3f}s',
            )
            self.assertTrue(
                any(g >= 0.36 for g in esc_gaps),
                f'Expected >= 360ms sentence pauses inside escalation, got max={max(esc_gaps, default=0):.3f}s',
            )

            outro_start = timed_beats[-1]['end']
            landing_pause = outro_start - timed_beats[-1]['voice_end']
            self.assertTrue(
                0.45 <= landing_pause <= 0.56,
                f'Expected 450-550ms landing pause before Margin Rule, got {landing_pause * 1000:.1f}ms',
            )

            tail_sec = measure_trailing_silence_sec(work_dir / 'outro.wav', threshold_db=-38.0)
            self.assertLess(tail_sec, 0.080, f'Expected outro trailing silence < 80ms, got {tail_sec * 1000:.1f}ms')

    def test_mouth_sync_holds_closed_lips_during_pauses_even_in_explaining_pose(self):
        windows = [(0.10, 0.45), (0.85, 1.25)]
        self.assertEqual(resolve_active_speech_state(True, 0.85, 0.25, speech_windows=windows), (True, 0.85))
        self.assertEqual(resolve_active_speech_state(True, 0.85, 0.65, speech_windows=windows), (False, 0.0))
        self.assertEqual(resolve_active_speech_state(True, 0.02, 0.25, speech_windows=windows), (False, 0.0))

        # Explaining pose has mouth_open_bias=0.34, which must NOT force an open mouth during pauses
        silent_rig = render_finley_rig('explaining', 'explaining', 1.0, False, 18, speech_energy=0.0)
        muted_rig = render_finley_rig('explaining', 'explaining', 1.0, True, 18, speech_energy=0.0)
        self.assertIsNone(ImageChops.difference(silent_rig, muted_rig).getbbox())

        # During a 400ms pause between words (t=0.65), rendered frame holds closed lips (zero tongue pixels #D97757)
        pause_frame = render_frame(
            self.theme_cfg, 'explainer', 'explaining', 'Per 100 g math', '', True, 19,
            current_t=0.65, speech_energy=0.80, speech_windows=windows,
            shot_role='revelation', shot_time=0.65, shot_span=2.0,
        )
        # Active speech frame at syllable peak (frame_idx=2, t=0.067 inside window or t=0.12, frame_idx=3) opens mouth
        speaking_frame = render_frame(
            self.theme_cfg, 'explainer', 'explaining', 'Per 100 g math', '', True, 2,
            current_t=0.12, speech_energy=0.95, speech_windows=windows,
            shot_role='revelation', shot_time=0.12, shot_span=2.0,
        )

        # Finley's lower-face mouth ROI (left lane in revelation without chart: x ~ 285, mouth_y ~ 976)
        mouth_box = (220, 940, 350, 1030)
        pause_px = pause_frame.crop(mouth_box)
        speak_px = speaking_frame.crop(mouth_box)
        pause_iter = pause_px.get_flattened_data() if hasattr(pause_px, 'get_flattened_data') else pause_px.getdata()
        speak_iter = speak_px.get_flattened_data() if hasattr(speak_px, 'get_flattened_data') else speak_px.getdata()
        pause_tongue = sum(1 for r, g, b in pause_iter if r > 150 and (r - b) > 60)
        speak_tongue = sum(1 for r, g, b in speak_iter if r > 150 and (r - b) > 60)
        self.assertEqual(pause_tongue, 0, f'Expected closed mouth during pause, found {pause_tongue} open-mouth tongue pixels')
        self.assertGreater(speak_tongue, 20, 'Expected open-mouth articulation during active speech window')

        # Consecutive pause frames both keep closed lips (no flapping) while subtle nod/breath stays natural
        pause_frame_2 = render_frame(
            self.theme_cfg, 'explainer', 'explaining', 'Per 100 g math', '', True, 22,
            current_t=0.73, speech_energy=0.80, speech_windows=windows,
            shot_role='revelation', shot_time=0.73, shot_span=2.0,
        )
        p2_px = pause_frame_2.crop(mouth_box)
        p2_iter = p2_px.get_flattened_data() if hasattr(p2_px, 'get_flattened_data') else p2_px.getdata()
        self.assertEqual(sum(1 for r, g, b in p2_iter if r > 150 and (r - b) > 60), 0)


if __name__ == '__main__':
    unittest.main()
