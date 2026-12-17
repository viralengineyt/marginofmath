"""The no-bank, no-tax-code rule covers global institutions and tax codes, not only US/UK ones."""
from pathlib import Path

import pytest

from engine.agents.script_agent import sanitize_universal_money_math_text, validate_short_ai_slop_and_purity
from engine.agents.script_packaging_rules import validate_universal_money_math_purity

PROMPTS = Path('config/themes/money_psychology')


@pytest.mark.parametrize('text', [
    'Claim Section 80C and park it in PPF',
    'The HDFC card offer looks free',
    'When the RBI cuts rates your EMI drops',
    'Max your RRSP before March',
    'Split it with Klarna',
    'ANZ Bank pays 4%',
    'Pick the new tax regime',
])
def test_flags_global_banks_and_tax_codes(text):
    assert validate_universal_money_math_purity(text)


@pytest.mark.parametrize('text', [
    'A 0% plan feels free until month four',
    'Wise move: buy the pack you will finish',
    'Wait a sec, the shipping fee flips it',
    'Section 2 shows the real hourly rate',
    'Nab the bigger box only if you use it',
])
def test_leaves_everyday_words_alone(text):
    assert not validate_universal_money_math_purity(text)


def test_sanitizer_removes_institution_and_tax_terms():
    out = sanitize_universal_money_math_text('Save under Section 80C with PPF at SBI')
    assert not validate_universal_money_math_purity(out)


def test_short_script_with_bank_name_is_rejected():
    script = {'title': 'Why the ICICI card costs more', 'beats': [{'spoken_text': 'A $40 fee.'}]}
    assert 'bank' in validate_short_ai_slop_and_purity(script).lower()


@pytest.mark.parametrize('name', ['topic_prompt.md', 'script_prompt.md', 'critic_prompt.md', 'longform_prompt.md'])
def test_prompts_state_the_rule_and_global_audience(name):
    text = (PROMPTS / name).read_text(encoding='utf-8')
    assert 'regulator or central bank' in text
    assert 'US/UK' not in text
