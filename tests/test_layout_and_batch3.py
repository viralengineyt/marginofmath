import unittest
from pathlib import Path
import yaml

from engine.renderer.compositor import compute_finley_placement, render_frame
from engine.renderer.design_tokens import (
    boxes_overlap,
    get_palette,
    shorts_safe_boxes,
    surface_tokens,
)
from engine.renderer.finley_rig import FEET_BOT_NORM, HEAD_TOP_NORM, POSE_PARAMS


def _load_theme_cfg() -> dict:
    return yaml.safe_load(Path('config/themes/money_psychology/theme.yaml').read_text(encoding='utf-8'))


class TestLayoutAndBatch3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theme_cfg = _load_theme_cfg()

    def test_warm_ivory_and_cobalt_ivory_palettes(self):
        warm = get_palette(self.theme_cfg)
        self.assertEqual(warm['bg'], '#FAF9F5')
        self.assertEqual(warm['surface'], '#F0EEE6')
        self.assertEqual(warm['ink'], '#1F1E1D')
        self.assertEqual(warm['terracotta'], '#D97757')
        self.assertEqual(warm['teal'], '#2A8C82')
        self.assertEqual(warm['gold'], '#E0A938')

        alt_cfg = {'visuals': {**self.theme_cfg['visuals'], 'palette_variant': 'cobalt_ivory'}}
        cobalt = get_palette(alt_cfg)
        self.assertEqual(cobalt['bg'], '#F7F5EB')
        self.assertEqual(cobalt['accent'], '#1D5CE6')
        self.assertEqual(cobalt['callout_surface'], 'dark')
        self.assertEqual(surface_tokens('dark', alt_cfg)['text'], '#F7F5EB')

    def test_safe_zone_boxes_never_collide(self):
        boxes = shorts_safe_boxes(self.theme_cfg)
        ordered = [boxes['header'], boxes['stage'], boxes['timeline'], boxes['caption']]
        for i in range(len(ordered) - 1):
            self.assertFalse(
                boxes_overlap(ordered[i], ordered[i + 1], pad=4),
                f'Boxes {i} and {i + 1} overlap: {ordered[i]} vs {ordered[i + 1]}',
            )
            self.assertLessEqual(ordered[i][3] + 10, ordered[i + 1][1])

    def test_finley_placement_stays_inside_stage_across_all_roles(self):
        boxes = shorts_safe_boxes(self.theme_cfg)
        stage = boxes['stage']
        header = boxes['header']
        bounds = (header[0], header[2])

        scenarios = [
            ('hook', None, None, ['Option A', 'Option B'], True),
            ('escalation', None, None, ['Option A', 'Option B'], False),
            ('revelation', {'side': 'left', 'title': 'Math', 'equations': ['$1', '$2'], 'rows': [{'label': 'A', 'value': '$1'}, {'label': 'B', 'value': '$2'}]}, None, None, False),
            ('revelation', {'side': 'right', 'title': 'Math', 'rows': [{'label': 'A', 'value': '$1'}, {'label': 'B', 'value': '$2'}]}, None, None, False),
            ('payoff', {'side': 'left', 'title': 'Math', 'comparison_cards': [{'tag': 'A', 'result': '$10'}, {'tag': 'B', 'result': '$20'}]}, None, None, False),
            ('outro', None, None, None, False),
        ]
        for role, chart, bag_offers, choices, is_hook in scenarios:
            fx, fy, size = compute_finley_placement(stage, bounds, chart, bag_offers, choices, role, is_hook, 0.5)
            head_top = fy + round(size * HEAD_TOP_NORM)
            feet_bot = fy + round(size * FEET_BOT_NORM)
            self.assertGreater(head_top, header[3], f'Finley head overlaps header on {role}')
            self.assertGreaterEqual(head_top, stage[1], f'Finley head above stage on {role}')
            self.assertLessEqual(feet_bot, stage[3], f'Finley feet below stage on {role}')

    def test_render_full_bleed_frames_and_poses(self):
        for pose in ('neutral', 'thinking', 'explaining', 'stressed', 'confident', 'pointing_left', 'pointing_right'):
            self.assertIn(pose, POSE_PARAMS)

        timings = [
            {'word': 'Pay', 'start': 0.0, 'end': 0.3},
            {'word': 'six', 'start': 0.3, 'end': 0.6},
            {'word': 'dollars?', 'start': 0.6, 'end': 1.0},
        ]
        comparison_chart = {
            'side': 'left',
            'title': '25-Year Growth',
            'top_badge': 'BOTH 25 · $20,000 EACH',
            'milestones': ['Age 25', '35', '45', '65'],
            'comparison_cards': [
                {
                    'tag': 'PERSON A',
                    'title': 'Starts Now',
                    'steps': [{'label': 'Age 35', 'value': '$43K'}, {'label': 'Age 45', 'value': '$93K'}],
                    'result': '$434K',
                    'tone': 'gain',
                },
                {
                    'tag': 'PERSON B',
                    'title': 'Waits 10 Yrs',
                    'steps': [{'label': 'Age 35', 'value': '$20K'}, {'label': 'Age 45', 'value': '$43K'}],
                    'result': '$201K',
                    'tone': 'loss',
                },
            ],
        }
        frame = render_frame(
            theme_cfg=self.theme_cfg,
            scene_name='explainer',
            pose_name='explaining',
            badge_text='COMPOUND TIMING',
            caption_text='Pay six dollars?',
            is_speaking=True,
            frame_idx=15,
            word_timings=timings,
            current_t=0.4,
            is_hook=False,
            chart=comparison_chart,
            shot_role='revelation',
            shot_time=0.6,
            micro_tag=('$20K AT AGE 25 VS 35', 'cobalt'),
            timeline_progress=0.55,
        )
        self.assertEqual(frame.size, (1080, 1920))
        # Verify full-bleed Warm Editorial Ivory top-left corner with subtle act shift (no dark letterbox)
        self.assertEqual(frame.getpixel((5, 5)), (246, 249, 243))


if __name__ == '__main__':
    unittest.main()
