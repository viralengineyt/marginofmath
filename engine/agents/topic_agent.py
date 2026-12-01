import json
from pathlib import Path
import random
from engine.llm_client import generate_json

CONTRARIAN_TOPICS_56 = [
    ('Contrarian Debt & Rate Math', 'Why Paying Off Low-Rate Debt Early Can Hurt Your Math', 'living_room_storm', ['living_room_storm', 'thinking_pause', 'explainer']),
    ('Contrarian Debt & Rate Math', 'Why Minimum Payments Stretch a Small Balance for Years', 'living_room_storm', ['living_room_storm', 'thinking_pause', 'explainer']),
    ('Contrarian Debt & Rate Math', '0% Installment Offers: When Split Payments Backfire', 'checkout_counter', ['checkout_counter', 'living_room_storm', 'explainer']),
    ('Contrarian Debt & Rate Math', 'Longer Loan Terms Lower Monthly Bills but Spike Total Cost', 'checkout_counter', ['checkout_counter', 'thinking_pause', 'explainer']),
    ('Contrarian Debt & Rate Math', 'Debt Snowball vs Avalanche: Why Math and Motivation Clash', 'office_desk', ['office_desk', 'thinking_pause', 'explainer']),
    ('Contrarian Debt & Rate Math', 'Why Refinancing or Fee-Free Transfers Have Hidden Break-Evens', 'office_desk', ['office_desk', 'thinking_pause', 'explainer']),
    ('Contrarian Debt & Rate Math', 'How Late Fees and Compounding Interest Snowball Fast', 'living_room_storm', ['living_room_storm', 'explainer']),
    ('Contrarian Debt & Rate Math', 'Why Carrying Cash Instead of Clearing High-APR Debt Costs More', 'living_room_storm', ['living_room_storm', 'thinking_pause', 'explainer']),
    ('Pricing & Discount Illusions', 'Why a 40% Off Tag Can Still Be a Bad Deal', 'checkout_counter', ['checkout_counter', 'thinking_pause', 'explainer']),
    ('Pricing & Discount Illusions', 'Decoy Pricing: Why the Middle Tier Is Built to Nudge You', 'checkout_counter', ['checkout_counter', 'explainer']),
    ('Pricing & Discount Illusions', 'Buy-One-Get-One Deals When You Only Wanted One', 'grocery_aisle', ['grocery_aisle', 'checkout_counter', 'explainer']),
    ('Pricing & Discount Illusions', 'Unit Price vs Package Price: The Bulk-Buy Trap', 'grocery_aisle', ['grocery_aisle', 'thinking_pause', 'explainer']),
    ('Pricing & Discount Illusions', 'Cashback and Points: When Rewards Trigger Extra Spending', 'checkout_counter', ['checkout_counter', 'thinking_pause', 'explainer']),
    ('Pricing & Discount Illusions', 'Service, Delivery, and Booking Fees That Flip the Final Price', 'checkout_counter', ['checkout_counter', 'cafe', 'explainer']),
    ('Pricing & Discount Illusions', 'Free Trials That Rely on Human Inertia to Bill You', 'living_room_storm', ['living_room_storm', 'thinking_pause', 'explainer']),
    ('Pricing & Discount Illusions', 'Why Round-Number Prices Trick Your Spending Instincts', 'grocery_aisle', ['grocery_aisle', 'explainer']),
    ('Compounding, Cash & Time Math', 'Why Starting Small Now Beats Waiting for a Big Lump Sum', 'explainer', ['explainer', 'thinking_pause', 'office_desk']),
    ('Compounding, Cash & Time Math', 'The Rule of 72: Doubling vs Shrinking Purchasing Power', 'explainer', ['explainer', 'thinking_pause', 'grocery_aisle']),
    ('Compounding, Cash & Time Math', 'Why Idle Cash Quietly Loses Real Value Every Year', 'living_room_storm', ['living_room_storm', 'thinking_pause', 'explainer']),
    ('Compounding, Cash & Time Math', 'Nominal Return vs Real Return: The Math Most People Skip', 'office_desk', ['office_desk', 'thinking_pause', 'explainer']),
    ('Compounding, Cash & Time Math', 'Reinvesting Small Gains vs Spending Every Payout', 'explainer', ['explainer', 'cafe', 'thinking_pause']),
    ('Compounding, Cash & Time Math', 'Why Missing Key Market Days Skews Long-Term Averages', 'office_desk', ['office_desk', 'thinking_pause', 'explainer']),
    ('Compounding, Cash & Time Math', 'How Frequency of Compounding Changes the Final Number', 'explainer', ['explainer', 'thinking_pause', 'office_desk']),
    ('Compounding, Cash & Time Math', 'Emergency Funds: Safety Buffer vs Opportunity Cost', 'living_room_storm', ['living_room_storm', 'thinking_pause', 'explainer']),
    ('Housing, Assets & Ownership Math', 'Why Renting Can Beat Buying on Pure Math in Certain Markets', 'living_room_storm', ['living_room_storm', 'thinking_pause', 'explainer']),
    ('Housing, Assets & Ownership Math', 'The Hidden Ownership Costs Beyond Monthly Housing Payments', 'living_room_storm', ['living_room_storm', 'office_desk', 'explainer']),
    ('Housing, Assets & Ownership Math', 'Depreciating Assets vs Appreciation: A Reality Check', 'checkout_counter', ['checkout_counter', 'thinking_pause', 'explainer']),
    ('Housing, Assets & Ownership Math', 'Commute Costs: Fuel, Maintenance, and Hours Lost Weekly', 'office_desk', ['office_desk', 'living_room_storm', 'explainer']),
    ('Housing, Assets & Ownership Math', 'Annualizing Monthly Bills to See Their True Weight', 'living_room_storm', ['living_room_storm', 'thinking_pause', 'explainer']),
    ('Housing, Assets & Ownership Math', 'High Deductible vs Higher Premium: Where the Math Flips', 'office_desk', ['office_desk', 'thinking_pause', 'explainer']),
    ('Housing, Assets & Ownership Math', 'Shared Living & Splitting Fixed Costs: Real Math Impact', 'living_room_storm', ['living_room_storm', 'explainer']),
    ('Housing, Assets & Ownership Math', 'Upgrading Your Home or Car Right After a Pay Jump', 'office_desk', ['office_desk', 'checkout_counter', 'explainer']),
    ('Income, Taxes & Time Value', 'Why a Bigger Gross Raise Can Mean a Smaller Real Gain', 'office_desk', ['office_desk', 'thinking_pause', 'explainer']),
    ('Income, Taxes & Time Value', 'Effective Tax Rate vs Top Marginal Rate: Common Mix-Up', 'office_desk', ['office_desk', 'thinking_pause', 'explainer']),
    ('Income, Taxes & Time Value', 'Your Real Hourly Rate After Commute and Work Overhead', 'office_desk', ['office_desk', 'cafe', 'explainer']),
    ('Income, Taxes & Time Value', 'Side Hustle Revenue vs True Profit After Time & Costs', 'office_desk', ['office_desk', 'thinking_pause', 'explainer']),
    ('Income, Taxes & Time Value', 'Why Negotiating Early Compounds Across Your Career', 'office_desk', ['office_desk', 'explainer']),
    ('Income, Taxes & Time Value', 'High Income vs High Net Worth: Two Very Different Metrics', 'office_desk', ['office_desk', 'thinking_pause', 'explainer']),
    ('Income, Taxes & Time Value', 'The Break-Even Point of Buying Time vs Doing It Yourself', 'cafe', ['cafe', 'office_desk', 'thinking_pause']),
    ('Income, Taxes & Time Value', 'Irregular Income: Why Averaging Months Misleads Budgets', 'living_room_storm', ['living_room_storm', 'thinking_pause', 'explainer']),
    ('Behavioral Money Objections', 'Sunk Cost Fallacy: Why Past Spend Should Not Dictate Future Cash', 'thinking_pause', ['thinking_pause', 'checkout_counter', 'explainer']),
    ('Behavioral Money Objections', 'Loss Aversion: Why Losing Feels Roughly Twice as Loud as Gaining', 'living_room_storm', ['living_room_storm', 'thinking_pause', 'explainer']),
    ('Behavioral Money Objections', 'Mental Accounting: Why Money Is Fungible Despite Labels', 'cafe', ['cafe', 'thinking_pause', 'explainer']),
    ('Behavioral Money Objections', 'Present Bias: Why Future You Always Pays the Price', 'checkout_counter', ['checkout_counter', 'thinking_pause', 'explainer']),
    ('Behavioral Money Objections', 'Status Spending: Paying Extra for Signals Nobody Notices', 'checkout_counter', ['checkout_counter', 'office_desk', 'explainer']),
    ('Behavioral Money Objections', 'Decision Fatigue and Late-Day Impulse Choices', 'grocery_aisle', ['grocery_aisle', 'thinking_pause', 'explainer']),
    ('Behavioral Money Objections', 'Recency Bias: Chasing Yesterday\'s Numbers or Fear', 'office_desk', ['office_desk', 'thinking_pause', 'explainer']),
    ('Behavioral Money Objections', 'The Illusion of Control When Picking Single Bets', 'thinking_pause', ['thinking_pause', 'office_desk', 'explainer']),
    ('Everyday Trade-Off Math', 'Why Small Percentage Shifts Beat Big Dollar Headlines', 'explainer', ['explainer', 'thinking_pause', 'checkout_counter']),
    ('Everyday Trade-Off Math', 'Asymmetric Risk: Small Downside vs Large Upside', 'office_desk', ['office_desk', 'thinking_pause', 'explainer']),
    ('Everyday Trade-Off Math', 'Liquidity vs Yield: Why Locking Every Dollar Can Backfire', 'living_room_storm', ['living_room_storm', 'thinking_pause', 'explainer']),
    ('Everyday Trade-Off Math', 'Shrinkflation: Smaller Sizes Masking Higher Unit Prices', 'grocery_aisle', ['grocery_aisle', 'thinking_pause', 'explainer']),
    ('Everyday Trade-Off Math', 'Extended Warranties: When Self-Insuring Wins the Math', 'checkout_counter', ['checkout_counter', 'thinking_pause', 'explainer']),
    ('Everyday Trade-Off Math', 'Fixed vs Variable Expenses When Budgets Tighten', 'living_room_storm', ['living_room_storm', 'office_desk', 'explainer']),
    ('Everyday Trade-Off Math', 'Opportunity Cost: Every Dollar Chosen Blocks Another', 'cafe', ['cafe', 'thinking_pause', 'explainer']),
    ('Everyday Trade-Off Math', 'Why Simple Rules of Thumb Break Under Edge Cases', 'explainer', ['explainer', 'thinking_pause', 'office_desk']),
]


def _unwrap_dict(payload: object) -> dict:
    if isinstance(payload, dict):
        return payload
    if isinstance(payload, list) and payload and isinstance(payload[0], dict):
        return payload[0]
    return {}


def pick_topic(theme_cfg: dict, models_cfg: dict, history_path: Path, learnings: dict) -> dict:
    raw_hist = history_path.read_text(encoding='utf-8').strip() if history_path.exists() else ''
    history = json.loads(raw_hist) if raw_hist else []
    recent_titles = {h.get('title', '').lower() for h in history[-35:]}
    recent_scenes = [s for h in history[-5:] for s in h.get('scenes_used', [])]

    candidates = [item for item in CONTRARIAN_TOPICS_56 if item[1].lower() not in recent_titles]
    if not candidates:
        candidates = CONTRARIAN_TOPICS_56
    picked = random.choice(candidates)

    agent_cfg = models_cfg['agents']['topic']
    prompt = (
        f"Create a contrarian, objection-driven money math angle for Margin of Math ({theme_cfg['channel_handle']}) "
        f"for a global audience. Bucket: '{picked[0]}'. Base idea: '{picked[1]}'. "
        'Frame it so it pushes back against what most people assume first, then proves the math simply. '
        f"Avoid recent topics: {list(recent_titles)[-12:]} and vary away from recent scenes: {recent_scenes[-8:]}. "
        f"Learnings: {json.dumps(learnings)}. "
        'Return a single JSON object with keys: title, contrarian_objection, scenario, math_insight, suggested_scenes (list of 3-4 scenes).'
    )
    try:
        raw = generate_json(
            prompt=prompt,
            model=agent_cfg['primary'],
            thinking_level=agent_cfg.get('thinking_level'),
            timeout_sec=agent_cfg.get('timeout_sec', 45),
            fallback_model=agent_cfg.get('fallback'),
            fallback_thinking_level=agent_cfg.get('fallback_thinking_level'),
        )
        topic = _unwrap_dict(raw)
    except Exception:
        topic = {}

    topic.setdefault('title', picked[1])
    topic.setdefault('contrarian_objection', 'Most people assume the obvious choice wins—until they check the math.')
    topic.setdefault('scenario', picked[1])
    topic.setdefault('math_insight', 'Rates, timing, and hidden trade-offs change the outcome.')
    topic.setdefault('suggested_scenes', picked[3])
    topic['bucket'] = picked[0]
    topic['playlist_title'] = picked[0]
    return topic
