import sys
import types
import unittest
from pathlib import Path

import yaml

for _mod in ('google', 'google.oauth2', 'google.oauth2.credentials', 'googleapiclient', 'googleapiclient.discovery', 'googleapiclient.http'):
    if _mod not in sys.modules:
        sys.modules[_mod] = types.ModuleType(_mod)
setattr(sys.modules['google.oauth2.credentials'], 'Credentials', object)
setattr(sys.modules['googleapiclient.discovery'], 'build', lambda *a, **kw: None)
setattr(sys.modules['googleapiclient.http'], 'MediaFileUpload', object)

from engine.agents.critic_agent import validate_script
from engine.agents.script_packaging_rules import strip_channel_suffix, validate_packaging
from engine.agents.uploader_agent import _build_reach_metadata
from engine.renderer.closing import closing_line


def _load_theme_cfg() -> dict:
    return yaml.safe_load(Path('config/themes/money_psychology/theme.yaml').read_text(encoding='utf-8'))


def _valid_short_script() -> dict:
    return {
        'title': 'Hidden Checkout Fee: Pay $6 or Spend $14?',
        'description': 'Finley compares a $6 delivery fee against adding a $14 item for free shipping. Checking the total reveals an $8 jump.',
        'tags': ['checkout fees', 'free shipping', 'money math'],
        'beats': [
            {
                'story_role': 'hook',
                'spoken_text': 'Pay six dollars or spend fourteen?',
                'badge_text': '$8 higher total',
                'choices': ['Pay $6 fee', 'Spend $14'],
                'scene': 'checkout_counter',
                'pose': 'neutral',
                'camera_motion': 'steady',
                'pause_after_sec': 0.5,
            },
            {
                'story_role': 'escalation',
                'spoken_text': 'Your online basket sits at thirty dollars and standard shipping is six dollars, so adding a fourteen dollar soap bottle waives the fee and feels like a smart win.',
                'badge_text': '',
                'scene': 'checkout_counter',
                'pose': 'stressed',
                'camera_motion': 'steady',
                'pause_after_sec': 0.2,
            },
            {
                'story_role': 'pause',
                'spoken_text': '',
                'badge_text': '',
                'scene': 'thinking_pause',
                'pose': 'thinking',
                'camera_motion': 'steady',
                'pause_after_sec': 0.6,
            },
            {
                'story_role': 'revelation',
                'spoken_text': 'Paying shipping totals thirty six dollars, while chasing free shipping pushes the checkout total to forty four dollars right now.',
                'badge_text': '',
                'scene': 'explainer',
                'pose': 'explaining_chart_left',
                'camera_motion': 'steady',
                'pause_after_sec': 0.2,
                'chart': {
                    'side': 'left',
                    'title': 'Checkout total',
                    'equations': ['$30 + $6', '$30 + $14'],
                    'rows': [
                        {'label': 'Pay fee', 'value': '$36'},
                        {'label': 'Free ship', 'value': '$44'},
                    ],
                },
            },
            {
                'story_role': 'payoff',
                'spoken_text': 'Unless you already needed that item this week, chasing free shipping costs eight dollars extra.',
                'badge_text': '$8 difference',
                'scene': 'explainer',
                'pose': 'confident',
                'camera_motion': 'steady',
                'pause_after_sec': 0.2,
            },
        ],
    }


class TestScriptPackaging(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theme_cfg = _load_theme_cfg()
        cls.script_cfg = cls.theme_cfg['script']

    def test_valid_short_passes(self):
        script = _valid_short_script()
        self.assertEqual(validate_script(self.script_cfg, script), '')

    def test_staple_coffee_math_passes(self):
        title = 'Two $7.50 Coffee Bags Beat $20 Trips?'
        opening = 'Two coffee bags at seven fifty cost fifteen dollars, so why pay twenty?'
        closing = 'When you actually drink both bags, buying the pair saves five dollars.'
        full = f'{title} {opening} Two separate trips at $10 each equal $20, while $7.50 times two is $15. {closing}'
        self.assertEqual(validate_packaging(title, opening, closing, full), '')

    def test_compound_spoken_numbers_match_title_digits(self):
        title = 'Why Paying Off a $4,000 Car Loan Can Cost $160 vs $480'
        opening = 'Clearing four thousand dollars on your loan drains your cash.'
        closing = 'Keep your emergency buffer before paying low-rate debt.'
        full = (
            f'{title} {opening} Prepaying four thousand dollars saves one hundred sixty dollars, '
            f'while an emergency card balance costs four hundred eighty dollars. {closing}'
        )
        self.assertEqual(validate_packaging(title, opening, closing, full, video_format='short'), '')

    def test_rejects_textbook_opening(self):
        script = _valid_short_script()
        script['beats'][0]['spoken_text'] = 'Opportunity cost is defined as next.'
        err = validate_script(self.script_cfg, script)
        self.assertIn('textbook', err.lower())

    def test_rejects_hook_without_numbers(self):
        script = _valid_short_script()
        script['beats'][0]['spoken_text'] = 'Smaller cereal boxes cost more?'
        err = validate_script(self.script_cfg, script)
        self.assertIn('exact numbers', err.lower())

    def test_rejects_margin_of_math_in_title_and_uploader_strips_it(self):
        script = _valid_short_script()
        script['title'] = 'Hidden Checkout Fee: Pay $6 or Spend $14? | Margin of Math'
        err = validate_script(self.script_cfg, script)
        self.assertIn('Margin of Math', err)

        cleaned_title, _, _ = _build_reach_metadata(script, self.theme_cfg)
        self.assertEqual(cleaned_title, 'Hidden Checkout Fee: Pay $6 or Spend $14?')
        self.assertEqual(strip_channel_suffix('Commute Cost Trap - Margin of Math'), 'Commute Cost Trap')

    def test_rejects_currency_and_number_mismatch(self):
        script = _valid_short_script()
        script['title'] = 'Hidden Checkout Fee: Pay £6 or Spend £14?'
        err = validate_script(self.script_cfg, script)
        self.assertIn('currency', err.lower())

        script['title'] = 'Hidden Checkout Fee: Pay $9 or Spend $25?'
        err = validate_script(self.script_cfg, script)
        self.assertIn('headline number', err.lower())

    def test_rejects_doubles_claim_for_fifty_percent_increase(self):
        err = validate_packaging(
            'Why BOGO Half Off Doubles Your Bill',
            'Buying a second shirt at fifty percent off changes your total.',
            'You spent 1.5x instead of saving.',
            'Why BOGO Half Off Doubles Your Bill. A $20 shirt plus 50% off second shirt is +50% more spend, or 1.5x ($30).',
        )
        self.assertIn('+50%', err)

    def test_rejects_verbal_subscribe_and_stacked_ctas(self):
        script = _valid_short_script()
        script['beats'][-1]['spoken_text'] = 'Chasing free shipping costs eight dollars extra. Subscribe for more math!'
        err = validate_script(self.script_cfg, script)
        self.assertTrue(err)

        err_stacked = validate_packaging(
            'Hidden Checkout Fee: Pay $6 or Spend $14?',
            'Pay six dollars or spend fourteen?',
            'Would you pay the fee or add the item? Comment below with your pick!',
            'Pay $6 or spend $14. Total is $36 vs $44. Would you pay the fee or add the item? Comment below with your pick!',
        )
        self.assertIn('stacking', err_stacked.lower())

        err_third_person = validate_packaging(
            'Hidden Checkout Fee: Pay $6 or Spend $14?',
            'Pay six dollars or spend fourteen?',
            'Share this with a friend who pads their cart.',
            'Pay $6 or spend $14. Total is $36 vs $44. Share this with a friend who pads their cart.',
        )
        self.assertIn('third-person', err_third_person.lower())

    def test_closing_line_no_third_person_and_no_double_question(self):
        outro_cfg = self.theme_cfg['outro']
        line = closing_line(outro_cfg, 'Your shipping total is forty four dollars.')
        self.assertNotIn('friend', line.lower())
        self.assertTrue(line.endswith('?'))

        fallback = closing_line(outro_cfg, 'Would you pay the six dollar fee?')
        self.assertFalse(fallback.endswith('?'))


if __name__ == '__main__':
    unittest.main()
