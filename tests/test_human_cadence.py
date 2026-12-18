"""Human cadence for Shorts: no dead air after "Margin Rule:", varied sentence pauses, breaths at commas."""
from array import array
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import wave

from engine.renderer.audio_mixer import (
    human_pause_after,
    pacing_report,
    split_human_phrases,
    synth_sentence_paced_audio,
)

SR = 24000


def _write(wav_path: Path, spans, total):
    n = int(SR * total)
    pcm = array('h', [0] * n)
    for a, b in spans:
        for i in range(max(0, int(a * SR)), min(n, int(b * SR))):
            pcm[i] = int(11000 * math.sin(2 * math.pi * 300 * i / SR))
    with wave.open(str(wav_path), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())


async def _engine_like_tts(sentence, voice, rate, pitch, out_path):
    """Like a cloud voice: ~0.3s of silence before speech and ~0.5s after, short native comma gaps."""
    del voice, rate, pitch
    t = 0.30
    marks, spans = [], []
    for w in sentence.split():
        dur = 0.22
        spans.append((t, t + dur))
        marks.append({'word': w.strip(',:'), 'start': t, 'end': t + dur})
        t += dur + (0.08 if w.endswith((',', ':')) else 0.03)
    _write(Path(out_path), spans, t + 0.5)
    return marks


def _voiced(wav: Path):
    with wave.open(str(wav), 'rb') as wf:
        sr = wf.getframerate()
        data = array('h', wf.readframes(wf.getnframes()))
    hop = sr // 100
    return [max((abs(v) for v in data[i:i + hop]), default=0) > 1500 for i in range(0, len(data), hop)]


class TestHumanCadence(unittest.TestCase):
    def test_margin_rule_header_stays_with_rule(self):
        self.assertEqual(
            split_human_phrases('That is the gap. Margin Rule: compare both totals first.'),
            ['That is the gap.', 'Margin Rule: compare both totals first.'],
        )

    def test_pauses_vary_and_questions_get_longer(self):
        a = human_pause_after('This costs more than it looks.', 'Here is why it matters to you.')
        b = human_pause_after('Would you take that deal today?', 'Most people would say yes.')
        self.assertGreater(b, a)
        self.assertTrue(0.3 <= a <= 0.75)

    def _run(self, text):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / 'out.wav'
            with patch('engine.renderer.audio_mixer._synth_tts', side_effect=_engine_like_tts):
                marks, trim = synth_sentence_paced_audio(
                    text, out, voice='en-US-AndrewNeural', rate='+0%', pitch='+0Hz', work_dir=Path(tmp),
                    prefix='t', lead_pad=0.04, tail_pad=0.1, tempo=1.0, sample_rate=str(SR),
                    inter_sentence_pause_sec=0.48, human_cadence=True,
                )
            return marks, trim, _voiced(out)

    def test_no_dead_air_and_real_word_marks(self):
        marks, trim, voiced = self._run(
            'Keeping extra cash feels safe, but the card keeps charging. Margin Rule: compare both totals first.'
        )
        self.assertEqual(trim, 0.0)
        words = [m['word'] for m in marks]
        self.assertIn('Rule', words)
        i = words.index('Rule')
        header_gap = marks[i + 1]['start'] - marks[i]['end']
        self.assertTrue(0.2 <= header_gap <= 0.5, header_gap)  # was ~1.4s on real Shorts
        j = words.index('charging.')
        sentence_gap = marks[j + 1]['start'] - marks[j]['end']
        self.assertTrue(0.35 <= sentence_gap <= 0.95, sentence_gap)  # engine's own 0.8s silence is gone
        k = words.index('safe')
        self.assertGreaterEqual(marks[k + 1]['start'] - marks[k]['end'], 0.2)  # breath at the comma
        # Marks line up with the audio: every word's middle is voiced.
        for m in marks:
            self.assertTrue(voiced[int((m['start'] + m['end']) / 2 * 100)], m)

    def test_pacing_report(self):
        marks = [{'word': 'a', 'start': 0.0, 'end': 0.3}, {'word': 'b', 'start': 0.35, 'end': 0.6},
                 {'word': 'c', 'start': 1.1, 'end': 1.4}]
        rep = pacing_report(marks, 1.5)
        self.assertEqual(rep['pauses'], 1)
        self.assertAlmostEqual(rep['longest_run_sec'], 0.6)


if __name__ == '__main__':
    unittest.main()


def test_margin_rule_never_says_because_twice():
    from engine.renderer.closing import bridge_margin_rule_to_hook
    out = bridge_margin_rule_to_hook('Margin Rule: start small now, because time beats larger later', 'A $50 start beats $200 later.')
    assert out.lower().count('because') == 1
    assert out.endswith('—which explains why')
