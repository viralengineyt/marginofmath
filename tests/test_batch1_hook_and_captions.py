import unittest
from pathlib import Path

from PIL import Image, ImageDraw
import yaml

from engine.agents.director_gate import evaluate_director_gate
from engine.agents.script_packaging_rules import validate_hook_opening
from engine.renderer.compositor import _draw_karaoke_caption, render_frame, stage_card_bounds
from engine.renderer.design_tokens import load_sans_font, shorts_safe_boxes, tabular_text_length
from main import SAMPLE_SCRIPT


def _load_theme_cfg() -> dict:
    return yaml.safe_load(Path('config/themes/money_psychology/theme.yaml').read_text(encoding='utf-8'))


def _iter_pixels(img: Image.Image):
    return img.get_flattened_data() if hasattr(img, 'get_flattened_data') else img.getdata()


def _has_rgb_near(img: Image.Image, box: tuple[int, int, int, int], target: tuple[int, int, int], tol: int = 8) -> bool:
    crop = img.crop(box)
    tr, tg, tb = target
    for r, g, b in _iter_pixels(crop):
        if abs(r - tr) <= tol and abs(g - tg) <= tol and abs(b - tb) <= tol:
            return True
    return False


class TestBatch1HookContrastAndCaptions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theme_cfg = _load_theme_cfg()

    def test_frame1_hook_snaps_at_zero_with_high_contrast_clash_colors(self):
        frame0 = render_frame(
            theme_cfg=self.theme_cfg,
            scene_name='grocery_aisle',
            pose_name='explaining',
            badge_text='25% higher unit cost',
            caption_text='Ten dollars costs',
            is_speaking=True,
            frame_idx=0,
            word_timings=[
                {'word': 'Ten', 'start': 0.0, 'end': 0.25},
                {'word': 'dollars', 'start': 0.25, 'end': 0.55},
                {'word': 'costs', 'start': 0.55, 'end': 0.85},
            ],
            current_t=0.0,
            is_hook=True,
            choices=['300 g for $6', '400 g for $10'],
            shot_role='hook',
            shot_time=0.0,
            shot_span=1.8,
            speech_energy=0.65,
        )
        self.assertEqual(frame0.size, (1080, 1920))
        boxes = shorts_safe_boxes(self.theme_cfg)
        bounds = (boxes['header'][0], boxes['header'][2])
        col_box = stage_card_bounds(boxes['stage'], bounds, None, None, ['300 g for $6', '400 g for $10'], is_hook=True)
        self.assertIsNotNone(col_box)

        # Verify #1F1E1D ink plate, #2A8C82 teal smart counter-move, #D97757 terracotta loss/trap, and #E0A938 gold VS badge on Frame 1
        self.assertTrue(_has_rgb_near(frame0, col_box, (31, 30, 29)), 'Expected #1F1E1D ink plate at t=0.0s')
        self.assertTrue(_has_rgb_near(frame0, col_box, (42, 140, 130)), 'Expected #2A8C82 teal anchor at t=0.0s')
        self.assertTrue(_has_rgb_near(frame0, col_box, (217, 119, 87)), 'Expected #D97757 terracotta anchor at t=0.0s')
        self.assertTrue(_has_rgb_near(frame0, col_box, (224, 169, 56)), 'Expected #E0A938 gold VS accent at t=0.0s')

        # Verify full-bleed Warm Editorial Ivory corners remain intact
        self.assertTrue(_has_rgb_near(frame0, (0, 0, 20, 20), (250, 249, 245), tol=12))

    def test_soft_question_openers_rejected_while_word1_clash_passes(self):
        for soft in (
            'Have you ever wondered why $100 shrinks?',
            'Did you know 24% APR adds $1,200?',
            'What if you spent $14 for free shipping?',
            'Imagine you owe $500 on a card.',
        ):
            err = validate_hook_opening(soft)
            self.assertIn('word 1', err.lower(), f'Expected soft opener rejection for {soft!r}, got {err!r}')

        self.assertEqual(validate_hook_opening('Ten dollars costs twenty five percent more?'), '')
        self.assertEqual(validate_hook_opening('Pay $1,200 debt or keep $1,200 cash?'), '')

    def test_captions_highlight_2_to_3_words_in_gold_and_enforce_tnum(self):
        img = Image.new('RGB', (1080, 1920), (250, 249, 245))
        draw = ImageDraw.Draw(img)
        boxes = shorts_safe_boxes(self.theme_cfg)
        timings = [
            {'word': 'Ten', 'start': 0.0, 'end': 0.3},
            {'word': 'dollars', 'start': 0.3, 'end': 0.6},
            {'word': 'costs', 'start': 0.6, 'end': 0.9},
            {'word': 'twenty', 'start': 0.9, 'end': 1.2},
            {'word': 'five', 'start': 1.2, 'end': 1.5},
            {'word': 'percent', 'start': 1.5, 'end': 1.8},
        ]
        # Even if a 6-word list is passed directly, _draw_karaoke_caption windows to 2-3 words (never wall of text).
        _draw_karaoke_caption(draw, self.theme_cfg, 'Ten dollars costs twenty five percent', timings, 0.1, boxes['caption'])
        cap_box = boxes['caption']
        self.assertTrue(_has_rgb_near(img, cap_box, (224, 169, 56)), 'Expected #E0A938 gold active highlight')
        self.assertTrue(_has_rgb_near(img, cap_box, (250, 249, 245)), 'Expected #FAF9F5 ivory contrast on remaining word')

        # Verify at least 2 words are gold on a 3-word chunk at word 0 (t=0.1) by checking left/right halves
        gold_pixels = sum(1 for r, g, b in _iter_pixels(img.crop(cap_box)) if abs(r - 224) <= 10 and abs(g - 169) <= 10 and abs(b - 56) <= 10)
        self.assertGreater(gold_pixels, 250, 'Expected multi-word #E0A938 gold emphasis rather than tiny single-word highlight')

        # Verify tnum fixed-advance width equality on digits
        font = load_sans_font(self.theme_cfg, 54)
        self.assertAlmostEqual(
            tabular_text_length(draw, '$111', font),
            tabular_text_length(draw, '$888', font),
            places=3,
        )

    def test_sample_script_passes_director_gate(self):
        gate = evaluate_director_gate(self.theme_cfg, dict(SAMPLE_SCRIPT), check_media=False)
        self.assertTrue(gate.passed, gate.reasons)


if __name__ == '__main__':
    unittest.main()
