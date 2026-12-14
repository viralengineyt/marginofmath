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

from engine.agents.editor_agent import iter_short_frames
from engine.renderer.audio_mixer import (
    build_timed_audio_and_timeline,
    measure_trailing_silence_sec,
    trim_and_pace_segment,
)
from engine.renderer.compositor import (
    MIN_MOUTH_HOLD_SEC,
    MIN_PAUSE_GAP_SEC,
    MouthStateHysteresis,
    build_debounced_speech_windows,
    render_frame,
    resolve_active_speech_state,
)
from engine.renderer.finley_rig import render_finley_rig
from main import SAMPLE_SCRIPT


def _write_continuous_speech_with_room_tone(
    wav_path: Path,
    word_spans: list[tuple[float, float]],
    *,
    total_sec: float,
    sr: int = 24000,
    room_amp: int = 85,
) -> None:
    """Write speech spans on top of unbroken ambient room tone (never raw digital zero)."""
    n_samples = int(sr * total_sec)
    samples = array('h', (int(room_amp * math.sin(2.0 * math.pi * 67.0 * i / sr)) for i in range(n_samples)))
    for t0, t1 in word_spans:
        for i in range(max(0, int(t0 * sr)), min(n_samples, int(t1 * sr))):
            samples[i] = max(
                -32767,
                min(32767, samples[i] + int(11500 * math.sin(2.0 * math.pi * 340.0 * i / sr))),
            )
    with wave.open(str(wav_path), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(samples.tobytes())


class TestContinuousProsodyAndDebouncedMouthSync(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theme_cfg = yaml.safe_load(
            Path('config/themes/money_psychology/theme.yaml').read_text(encoding='utf-8')
        )

    def test_continuous_tts_preserves_natural_punctuation_pauses_without_splicing(self):
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            src_wav = tmp_dir / 'continuous.wav'
            sr = 24000
            # Continuous TTS clip containing a 90ms inter-word gap, 260ms comma breath, and 360ms period pause.
            words = [
                ('Morning,', 0.04, 0.34),
                ('coffee', 0.60, 0.90),    # 260ms natural comma pause preserved
                ('is', 0.99, 1.15),        # 90ms normal word spacing
                ('cold.', 1.24, 1.54),     # 90ms normal word spacing
                ('Check', 1.90, 2.20),     # 360ms period pause preserved
                ('now.', 2.29, 2.60),
            ]
            _write_continuous_speech_with_room_tone(src_wav, [(s, e) for _, s, e in words], total_sec=2.80, sr=sr)
            raw_marks = [{'word': w, 'start': s, 'end': e} for w, s, e in words]

            out_wav = tmp_dir / 'paced_continuous.wav'
            adj_marks, _ = trim_and_pace_segment(
                src_wav,
                out_wav,
                raw_marks,
                lead_pad=0.02,
                tail_pad=0.08,
                tempo=1.0,
                sample_rate=str(sr),
                preserve_natural_pauses=True,
            )
            self.assertEqual(len(adj_marks), len(words))
            comma_gap = adj_marks[1]['start'] - adj_marks[0]['end']
            normal_gap = adj_marks[2]['start'] - adj_marks[1]['end']
            sentence_gap = adj_marks[4]['start'] - adj_marks[3]['end']
            self.assertAlmostEqual(comma_gap, 0.26, delta=0.02)
            self.assertAlmostEqual(normal_gap, 0.09, delta=0.02)
            self.assertAlmostEqual(sentence_gap, 0.36, delta=0.02)

            # Confirm room tone inside pauses remained continuous (zero raw dead-air dropouts)
            with wave.open(str(out_wav), 'rb') as wf:
                paced = array('h', wf.readframes(wf.getnframes()))
            mid_pause_start = int(0.42 * sr)
            mid_pause_end = int(0.52 * sr)
            pause_peak = max(abs(x) for x in paced[mid_pause_start:mid_pause_end])
            self.assertGreater(pause_peak, 25, 'Expected natural continuous room tone inside pause without dead-air cuts')

    def test_short_timeline_continuous_synthesis_45_55s_and_80ms_loop_tail(self):
        with TemporaryDirectory() as tmp:
            work_dir = Path(tmp)
            sr = 24000
            synth_calls: list[str] = []

            async def fake_synth(text, voice, rate, pitch, out_mp3):
                del voice, rate, pitch
                synth_calls.append(text)
                tokens = text.split()
                t = 0.04
                marks = []
                spans = []
                for w in tokens:
                    dur = max(0.18, min(0.32, 0.036 * len(w) + 0.14))
                    spans.append((t, t + dur))
                    marks.append({'word': w, 'start': t, 'end': t + dur})
                    if w.endswith(('.', '?', '!')):
                        t += dur + 0.34
                    elif w.endswith((',', '—')):
                        t += dur + 0.24
                    else:
                        t += dur + 0.05
                _write_continuous_speech_with_room_tone(out_mp3, spans, total_sec=t + 0.12, sr=sr)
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

            # Exactly 1 continuous TTS synthesis pass per spoken beat + 1 outro pass (never split per clause)
            spoken_beats = [b for b in SAMPLE_SCRIPT['beats'] if b['spoken_text'].strip()]
            self.assertEqual(len(synth_calls), len(spoken_beats) + 1)
            self.assertTrue(45.0 <= total_dur <= 55.0, f'Expected 45-55s Short duration, got {total_dur:.2f}s')
            self.assertTrue(timed_beats[1].get('word_timings'))

            tail_sec = measure_trailing_silence_sec(work_dir / 'outro.wav', threshold_db=-38.0)
            self.assertLess(tail_sec, 0.080, f'Expected outro trailing silence < 80ms, got {tail_sec * 1000:.1f}ms')

    def test_debounced_mouth_sync_hysteresis_and_non_frozen_motion(self):
        self.assertGreaterEqual(MIN_MOUTH_HOLD_SEC, 0.150)
        self.assertEqual(MIN_PAUSE_GAP_SEC, 0.220)

        # Gaps < 220ms stay continuously speaking; only gaps >= 220ms trigger neutral closed-mouth idle.
        timings = [
            {'word': 'One', 'start': 0.10, 'end': 0.32},
            {'word': 'two', 'start': 0.44, 'end': 0.68},     # 120ms gap (< 220ms) -> stays active
            {'word': 'three,', 'start': 0.86, 'end': 1.10},  # 180ms gap (< 220ms) -> stays active
            {'word': 'four', 'start': 1.44, 'end': 1.72},    # 340ms gap (>= 220ms) -> closed-mouth idle
        ]
        windows = build_debounced_speech_windows(timings)
        self.assertEqual(len(windows), 2)
        self.assertEqual(windows[0], (0.10, 1.10))
        self.assertEqual(windows[1], (1.44, 1.72))

        # Inside continuous < 220ms inter-word gaps (even if raw speech energy dips mid-word), Finley keeps speaking smoothly
        self.assertTrue(resolve_active_speech_state(True, 0.01, 0.38, word_timings=timings)[0])
        self.assertTrue(resolve_active_speech_state(True, 0.00, 0.77, word_timings=timings)[0])
        # Inside >= 220ms pause gap (t=1.27), Finley holds neutral closed-mouth
        self.assertEqual(resolve_active_speech_state(True, 0.85, 1.27, word_timings=timings), (False, 0.0))

        # Sequential MouthStateHysteresis enforces >= 150ms minimum hold per state
        tracker = MouthStateHysteresis(min_hold_sec=0.150, min_pause_gap_sec=0.220)
        states: list[tuple[float, bool]] = []
        for idx in range(20):
            t = round(idx * (1.0 / 30.0), 4)
            # Noisy alternating desired state every 33ms
            desired = (idx % 2 == 0)
            active, _ = tracker.update(desired, 0.75, t)
            states.append((t, active))
        switch_times = [
            states[i][0]
            for i in range(1, len(states))
            if states[i][1] != states[i - 1][1]
        ]
        self.assertTrue(len(switch_times) >= 1)
        prev_t = states[0][0]
        for sw_t in switch_times:
            self.assertGreaterEqual(sw_t - prev_t + 1e-6, 0.150, f'State switched too fast: {sw_t - prev_t:.3f}s < 150ms')
            prev_t = sw_t

        # Verify visual frames render continuously (no frame freeze) across a >= 220ms natural pause, while holding closed lips
        chart = {
            'side': 'right',
            'title': 'Cost per 100 g',
            'rows': [{'label': '300 g bag', 'value': '$2.00'}, {'label': '400 g bag', 'value': '$2.50'}],
        }
        pause_f1 = render_frame(
            self.theme_cfg, 'living_room_storm', 'explaining', 'Cold coffee', '', True, 37,
            camera_motion='zoom_in', beat_progress=0.30, word_timings=None,
            speech_word_timings=timings, current_t=1.25, chart=chart,
            shot_role='escalation', shot_time=1.25, shot_span=4.0, chart_elapsed=1.25,
            speech_energy=0.80,
        )
        pause_f2 = render_frame(
            self.theme_cfg, 'living_room_storm', 'explaining', 'Cold coffee', '', True, 39,
            camera_motion='zoom_in', beat_progress=0.35, word_timings=None,
            speech_word_timings=timings, current_t=1.31, chart=chart,
            shot_role='escalation', shot_time=1.31, shot_span=4.0, chart_elapsed=1.31,
            speech_energy=0.80,
        )
        # Frames during pause keep advancing background/camera/chart animations smoothly (not frozen!)
        self.assertIsNotNone(ImageChops.difference(pause_f1, pause_f2).getbbox())

        # During pause frames, Finley holds closed lips (zero tongue pixels #D97757) while open during speech
        # With chart={'side': 'right'}, Finley stands in the left lane around x ~ 285
        mouth_box = (210, 930, 360, 1040)
        p_px = pause_f1.crop(mouth_box)
        p_iter = p_px.get_flattened_data() if hasattr(p_px, 'get_flattened_data') else p_px.getdata()
        self.assertEqual(sum(1 for r, g, b in p_iter if r > 150 and (r - b) > 60), 0)

        speak_f = render_frame(
            self.theme_cfg, 'living_room_storm', 'explaining', 'Cold coffee', '', True, 2,
            camera_motion='zoom_in', beat_progress=0.05, word_timings=None,
            speech_word_timings=timings, current_t=0.20, chart=chart,
            shot_role='escalation', shot_time=0.20, shot_span=4.0, chart_elapsed=0.20,
            speech_energy=0.95,
        )
        s_px = speak_f.crop(mouth_box)
        s_iter = s_px.get_flattened_data() if hasattr(s_px, 'get_flattened_data') else s_px.getdata()
        self.assertGreater(sum(1 for r, g, b in s_iter if r > 150 and (r - b) > 60), 20)

        short_beats = [
            {
                'story_role': 'escalation',
                'scene': 'living_room_storm',
                'pose': 'explaining',
                'camera_motion': 'zoom_in',
                'spoken_text': 'One two three, four.',
                'badge_text': 'Pause test',
                'pause_after_sec': 0.0,
                'start': 0.0,
                'end': 1.9,
                'voice_start': 0.10,
                'voice_end': 1.72,
                'word_timings': timings,
                'speech_windows': [(w['start'], w['end']) for w in timings],
                'caption_chunks': [],
                'rhythm_beats': [],
            }
        ]
        frames = list(iter_short_frames(self.theme_cfg, short_beats, 1.9))
        self.assertEqual(len(frames), 57)
        # Adjacent frames in the 340ms pause (t=1.233 and t=1.267, idx=37 and idx=38) differ continuously (rain/camera/breath)
        self.assertIsNotNone(ImageChops.difference(frames[37], frames[38]).getbbox())


if __name__ == '__main__':
    unittest.main()
