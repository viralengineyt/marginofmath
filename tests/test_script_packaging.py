import json
import sys
import types
import unittest
from pathlib import Path

from unittest.mock import patch

import yaml

for _mod in ('google', 'google.oauth2', 'google.oauth2.credentials', 'googleapiclient', 'googleapiclient.discovery', 'googleapiclient.http'):
    if _mod not in sys.modules:
        sys.modules[_mod] = types.ModuleType(_mod)
setattr(sys.modules['google.oauth2.credentials'], 'Credentials', object)
setattr(sys.modules['googleapiclient.discovery'], 'build', lambda *a, **kw: None)
setattr(sys.modules['googleapiclient.http'], 'MediaFileUpload', object)

from engine.agents.critic_agent import validate_script
from engine.agents.instagram_uploader import build_instagram_caption, validate_instagram_caption
from engine.agents.script_memory import load_recent_scripts, record_recent_script
from engine.agents.script_packaging_rules import (
    classify_opening_structure,
    classify_title_pattern,
    has_ai_cliche,
    strip_channel_suffix,
    validate_description_clean,
    validate_human_voice,
    validate_opening_variety,
    validate_packaging,
    validate_title_variety,
)
from engine.agents.uploader_agent import _build_reach_metadata
from engine.renderer.closing import closing_line
from engine.weekly_episode import build_sample_longform_episode, plan_longform_episode, validate_longform_episode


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

    def test_banned_ai_cliches_rejected_in_short_and_longform(self):
        cliches = (
            "Let's dive in and check the numbers.",
            "In today's video we compare two receipts.",
            "Here's the catch with that offer.",
            "Imagine this: your rent doubles.",
            "Moreover, the monthly fee climbs.",
            "Crucially, liquidity matters most.",
            "Let's delve into the real cost.",
            "That small tweak is a game-changer.",
            "Unlock hidden savings in your budget.",
            "Picture this on a rainy Tuesday.",
        )
        for line in cliches:
            self.assertTrue(has_ai_cliche(line), f'Expected AI cliché detection for {line!r}')
            self.assertIn('AI clichés', validate_human_voice(line))

        bad_short = _valid_short_script()
        bad_short['beats'][1]['spoken_text'] += " Here's the catch with free shipping."
        err = validate_script(self.script_cfg, bad_short)
        self.assertIn('AI clichés', err)

        plan = plan_longform_episode([{'video_id': 'seed', 'title': 'Seed'}], self.theme_cfg, tier='pilot_8_9m')
        ep = build_sample_longform_episode(plan, self.theme_cfg)
        self.assertEqual(validate_longform_episode(ep, plan, [{'video_id': 'seed', 'title': 'Seed'}]), '')
        ep['scenes'][2]['spoken_text'] += " Moreover, cash flow is crucial."
        lf_err = validate_longform_episode(ep, plan, [{'video_id': 'seed', 'title': 'Seed'}])
        self.assertIn('AI clichés', lf_err)

    def test_formulaic_titles_rejected_and_title_and_opening_variety_enforced(self):
        # Formulaic / colon-heavy / truth-clickbait titles are rejected
        for bad_title in (
            '4% Car Loan vs Cash: The Truth!',
            'Hidden Fees: Budget Math: Why $14 Matters',
            'Unlock $500 Savings Fast',
        ):
            err = validate_packaging(
                bad_title,
                'Fourteen dollars beats paying fifty?',
                'Keep your cash buffer.',
                f'{bad_title}. Fourteen dollars vs fifty dollars ($500). Keep your cash buffer.',
                video_format='short',
            )
            self.assertTrue(err, f'Expected rejection for formulaic title {bad_title!r}')

        # Consecutive title variety catches back-to-back identical openers or colon-splits
        self.assertEqual(classify_title_pattern('Why $85,000 Still Feels Broke After Taxes')['opener'], 'why')
        self.assertIn(
            'Vary title phrasing',
            validate_title_variety(
                'Why $14 Daily Coffee Hurts Your Deposit',
                ['Why $85,000 Still Feels Broke After Taxes'],
            ),
        )
        self.assertEqual(
            validate_title_variety(
                'The $14 Habit Quietly Costing You a House Deposit',
                ['Why $85,000 Still Feels Broke After Taxes'],
            ),
            '',
        )
        self.assertIn(
            'three question titles',
            validate_title_variety(
                'Can $14 Coffee Cost a House Deposit?',
                ['Why Do Raises Disappear?', 'Pay Off Debt or Keep Cash?'],
            ),
        )

        # Narrative opening structure variety catches repeated opening sentence frames
        self.assertEqual(classify_opening_structure('Pay $6 or spend $14?'), 'binary_choice')
        self.assertIn(
            'Vary the opening sentence structure',
            validate_opening_variety(
                'Keep $4,000 cash or pay off debt?',
                ['Pay $6 shipping or spend $14?'],
            ),
        )
        self.assertEqual(
            validate_opening_variety(
                'On a rainy Tuesday, a $14.99 renewal hits your account.',
                ['Pay $6 shipping or spend $14?'],
            ),
            '',
        )

        # script_memory records title_pattern and opening_structure
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            recent_path = tmp_dir / 'recent_scripts.json'
            hist_path = tmp_dir / 'history.json'
            hist_path.write_text('[]', encoding='utf-8')
            entry = record_recent_script(
                _valid_short_script(),
                topic={'id': 'shipping-threshold', 'scenario': 'Checkout $6 fee vs $14 soap'},
                path=recent_path,
                history_path=hist_path,
            )
            self.assertTrue(entry.get('title_pattern'))
            self.assertEqual(entry.get('opening_structure'), 'binary_choice')
            loaded = load_recent_scripts(recent_path, hist_path)
            self.assertEqual(loaded[0]['opening_structure'], 'binary_choice')

    def test_clean_youtube_description_and_tight_instagram_caption(self):
        import re

        script = _valid_short_script()
        script['title'] = 'The $14 Habit Quietly Costing You $44'
        script['description'] = (
            'Tossing a $14 bottle into your basket to skip a $6 fee pushes your bill to $44. '
            'Compare the final receipt before chasing free shipping.'
        )
        script['margin_rule'] = 'Margin Rule: pay the six-dollar fee instead of forcing a fourteen-dollar add-on.'
        _, yt_desc, _ = _build_reach_metadata(script, self.theme_cfg, video_format='short')
        yt_hashtags = re.findall(r'#\w+', yt_desc)
        self.assertLessEqual(len(yt_hashtags), 3)
        self.assertEqual(validate_description_clean(script['description']), '')

        # Keyword-stuffed or hashtag-wall descriptions fail clean validation
        self.assertIn(
            'hashtag walls',
            validate_description_clean('Budgeting tips #money #finance #saving #wealth #investing'),
        )
        self.assertIn(
            'keyword stuffing',
            validate_description_clean('money math, personal finance, budget tips, saving money, frugal living, wealth'),
        )

        # Instagram caption is tight (<= 2 body sentences, <= 3 hashtags, zero YouTube wording)
        ig_caption = build_instagram_caption(script, self.theme_cfg, topic={'id': 'shipping-threshold'})
        self.assertEqual(validate_instagram_caption(ig_caption), '')
        ig_hashtags = re.findall(r'#\w+', ig_caption)
        self.assertLessEqual(len(ig_hashtags), 3)
        self.assertNotIn('youtu', ig_caption.lower())
        self.assertNotIn('subscribe', ig_caption.lower())

    def test_script_agent_repairs_repeated_title_and_opening_structure(self):
        from engine.agents.script_agent import write_script

        models_cfg = yaml.safe_load(Path('config/models.yaml').read_text(encoding='utf-8'))
        topic = {
            'id': 'shipping-threshold',
            'bucket': 'Pricing & Discount Illusions',
            'idea': 'Spend $14 to save $6 shipping',
            'opening_scene': 'checkout_counter',
            'topic_pillar': 'hidden_fees',
            'blocked_titles': ['Why $19 Subscriptions Drain Your Checking'],
            'blocked_hooks': ['Pay $6 fee or spend $14?'],
        }
        repeated_draft = _valid_short_script()
        repeated_draft['title'] = 'Why $14 Soap Raises a $6 Shipping Fee'  # repeats 'why' opener
        repeated_draft['beats'][1]['spoken_text'] = (
            "Your online checkout basket sits at thirty dollars with a six-dollar standard shipping charge right now, so tossing a "
            "fourteen-dollar soap bottle wipes out the fee and feels like a smart move until you look at "
            "the final total leaving your checking account."
        )
        repeated_draft['beats'][3]['spoken_text'] = (
            "Paying the six-dollar delivery fee puts thirty-six dollars on your card tonight, while chasing free "
            "shipping with that fourteen-dollar soap bottle sends your checkout bill straight up to forty-four dollars right now."
        )
        repeated_draft['beats'][4]['spoken_text'] = (
            "Unless that exact soap bottle was already sitting on your weekly shopping list, chasing free shipping quietly "
            "costs you eight extra dollars at the register."
        )

        varied_draft = json.loads(json.dumps(repeated_draft))
        varied_draft['title'] = 'The $14 Checkout Habit Costing You $8'
        varied_draft['beats'][0]['spoken_text'] = 'On a Tuesday night, dodging six dollars costs fourteen.'
        varied_draft['beats'][0]['choices'] = ['Pay $6 fee', 'Spend $14']

        calls = {'n': 0}

        def fake_gen(**kwargs):
            del kwargs
            calls['n'] += 1
            return repeated_draft if calls['n'] == 1 else varied_draft

        with (
            patch('engine.agents.script_agent.generate_json', side_effect=fake_gen),
            patch('engine.agents.script_agent.select_companion_explainer', return_value=None),
        ):
            out = write_script(self.theme_cfg, models_cfg, topic, story_mode=True)

        self.assertEqual(calls['n'], 2)
        self.assertEqual(out['title'], 'The $14 Checkout Habit Costing You $8')


if __name__ == '__main__':
    unittest.main()
