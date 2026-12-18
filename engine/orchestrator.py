from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

from engine.agents.analyst_agent import next_experiment, run_analyst
from engine.agents.analytics_ingestion import ingest_youtube_analytics
from engine.agents.critic_agent import critique_script
from engine.agents.director_agent import direct
from engine.agents.director_gate import evaluate_director_gate, record_learned_rule
from engine.agents.editor_agent import render_short
from engine.agents.qa_agent import inspect_video
from engine.agents.review_hold import ShortHeldForReview, is_real_review_rejection, should_hold_short
from engine.agents.script_agent import repair_short_script, write_script
from engine.agents import two_paths
from engine.agents.script_packaging_rules import validate_universal_money_math_purity
from engine.agents import series as short_series
from engine.agents import episode_teaser
from engine.agents import obviousness_gate
from engine.agents.planner_agent import build_video_brief
from engine.agents.topic_agent import pick_topic
from engine.agents.video_qa_gate import _analyze_audio_pauses, probe_video_stream
from engine.renderer.audio_mixer import PacingError


_SHORT_FALLBACK_PILLARS: tuple[dict, ...] = (
    {
        'pillar': 'compounding',
        'title': 'Why Starting at 25 Beats 35 by $380,000',
        'description': 'Investing $300 a month at age 25 versus age 35 at 8% growth creates a $380,000 gap even though you only contributed $36,000 more.',
        'tags': ['compound interest', 'age 25 vs 35', 'investing math'],
        'margin_rule': 'Margin Rule: let time do the heavy lifting early—which explains why',
        'hook_spoken': 'Waiting ten years to save $300 a month—does the gap even matter?',
        'hook_badge': 'Age 25 vs 35?',
        'choices': ['Start @ Age 25', 'Wait Till 35?'],
        'esc_1': 'You tell yourself ten years can wait while $300 feels tight in your mid-twenties. Skipping those ten years saves $36,000 in contributions, so waiting looks harmless.',
        'esc_2': 'Most people assume catching up later with double payments closes the gap. It rarely does because the earliest dollars miss their highest compounding years.',
        'rev_1': 'At 8% annual growth to age 65, starting at 25 reaches roughly $972,000. Starting at 35 reaches about $592,000—a $380,000 shortfall.',
        'chart_title': 'Age 65 total',
        'chart_rows': [{'label': 'Start at 25', 'value': '$972,000'}, {'label': 'Wait till 35', 'value': '$592,000'}],
        'payoff': 'Ten extra early years turn $36,000 into $380,000 more at retirement.',
        'scene': 'office_desk',
    },
    {
        'pillar': 'inflation_drag',
        'title': 'Why $25,000 Cash Loses $4,450 in 5 Years',
        'description': 'Parking $25,000 in zero-yield cash during 4% inflation silently cuts purchasing power to $20,548 in five years.',
        'tags': ['inflation math', 'purchasing power', 'cash drag'],
        'margin_rule': 'Margin Rule: measure real buying power, never the nominal balance—which explains why',
        'hook_spoken': 'Keeping $25,000 in cash feels safe—until 4% inflation hits.',
        'hook_badge': '$25k vs 4%?',
        'choices': ['$25k @ 0% Cash', '4% Inflation?'],
        'esc_1': 'Your statement still prints $25,000 every single month, so nothing feels broken. Meanwhile groceries, rent, and utilities quietly climb 4% a year.',
        'esc_2': 'Zero nominal drop tricks our brain into treating idle cash as zero risk. Every year of standing still trims what that pile can actually buy.',
        'rev_1': 'After five years at 4% inflation, $25,000 only buys what $20,548 bought on day one. That is $4,452 in lost purchasing power without spending a cent.',
        'chart_title': '5-yr buying power',
        'chart_rows': [{'label': 'Day 1 value', 'value': '$25,000'}, {'label': 'Year 5 real', 'value': '$20,548'}],
        'payoff': 'Keeping excess cash idle quietly surrenders $4,452 in real household goods.',
        'scene': 'checkout_counter',
    },
    {
        'pillar': 'subscription_creep',
        'title': 'Why Four $15 Apps Drain $1,440 Fast',
        'description': 'Four harmless $15 monthly renewals add up to $720 a year—or $1,440 over two years of unnoticed autopay.',
        'tags': ['subscription creep', 'budget math', 'autopay trap'],
        'margin_rule': 'Margin Rule: multiply every monthly plan by twelve—which explains why',
        'hook_spoken': 'Four $15 apps look harmless—until you add up 24 months.',
        'hook_badge': '4 x $15/mo?',
        'choices': ['4 x $15 Apps', '24 Months?'],
        'esc_1': 'Each renewal hits on a random Tuesday for $15, smaller than lunch out. Because the charges arrive separately, your brain never groups them together.',
        'esc_2': 'Autopay removes the friction of tapping approve each month. Unused trials stay active for 24 months before anyone opens the statement.',
        'rev_1': 'Four $15 plans equal $60 every month, or $720 every single year. Across two years that quiet bundle pulls $1,440 straight from your budget.',
        'chart_title': '4 x $15 renewals',
        'chart_rows': [{'label': '1 month', 'value': '$60'}, {'label': '24 months', 'value': '$1,440'}],
        'payoff': 'Auditing four forgotten renewals puts $720 a year back in your pocket.',
        'scene': 'cafe',
    },
    {
        'pillar': 'fee_drag',
        'title': 'Why Free Shipping Costs You $320 a Year',
        'description': 'Adding a $14 filler item to dodge a $6 delivery fee leaves you $8 poorer—costing $320 across 40 orders.',
        'tags': ['free shipping', 'checkout math', 'hidden fees'],
        'margin_rule': 'Margin Rule: price the final receipt, never the fee—which explains why',
        'hook_spoken': 'Your cart is $30 with $6 shipping—add a $14 item for free delivery?',
        'hook_badge': '$36 vs $44?',
        'choices': ['$30 + $6 Ship', 'Add $14 Item?'],
        'esc_1': 'Your cart sits at $30 with a $6 shipping charge at checkout. Adding a $14 bottle of soap unlocks free delivery right away.',
        'esc_2': 'Scoring zero delivery feels like winning at checkout. Yet your account just dropped by $44 instead of $36 for an item you did not need.',
        'rev_1': 'Paying $44 instead of $36 creates an $8 cash loss on that single order. Repeat that 40 times a year and you waste $320.',
        'chart_title': 'Checkout total',
        'chart_rows': [{'label': 'Pay $6 fee', 'value': '$36'}, {'label': 'Free ship', 'value': '$44'}],
        'payoff': 'Paying the $6 fee directly saves $320 a year in unnecessary cart padding.',
        'scene': 'grocery_aisle',
    },
    {
        'pillar': 'savings_vs_investing',
        'title': 'Paying a 5% Loan Early Can Cost $5,300',
        'description': 'Pouring $10,000 into a 5% loan instead of 8% compounding gives up $5,300 in net spread over 10 years.',
        'tags': ['debt vs investing', 'apr math', 'opportunity cost'],
        'margin_rule': 'Margin Rule: compare net rate spread and cash buffer—which explains why',
        'hook_spoken': 'Should you pay off a $10,000 loan at 5% or invest at 8%?',
        'hook_badge': '5% vs 8%?',
        'choices': ['Pay 5% Loan', 'Invest @ 8%?'],
        'esc_1': 'Wiping out a $10,000 balance at 5% feels responsible on payday. Yet draining your cash also strips away your emergency cushion.',
        'esc_2': 'Every extra dollar locked inside a fixed 5% loan can no longer compound at 8% or cover a surprise car repair.',
        'rev_1': 'Over ten years, $10,000 clearing 5% saves $6,289 in interest, while investing at 8% grows by $11,589—leaving $5,300 more net worth.',
        'chart_title': '10-yr net gain',
        'chart_rows': [{'label': 'Pay 5% debt', 'value': '$16,289'}, {'label': 'Grow at 8%', 'value': '$21,589'}],
        'payoff': 'Respecting the 3% rate spread keeps $5,300 working for you plus cash safety.',
        'scene': 'office_desk',
    },
)


def build_deterministic_short_script(topic: dict | None = None, seed_date: str | None = None) -> dict:
    """Deterministic Behavioral Money Math Short Fallback Generator (6 beats, 46-54s)."""
    t = topic or {}
    d_str = seed_date or datetime.now(timezone.utc).strftime('%Y-%m-%d')
    seed_src = f"{d_str}|{t.get('id', '')}|{t.get('topic_pillar', '')}"
    seed_idx = int(hashlib.md5(seed_src.encode('utf-8')).hexdigest(), 16)
    req_pillar = str(t.get('topic_pillar') or '').strip()
    tmpl = next((p for p in _SHORT_FALLBACK_PILLARS if p['pillar'] == req_pillar), None)
    if tmpl is None:
        tmpl = _SHORT_FALLBACK_PILLARS[seed_idx % len(_SHORT_FALLBACK_PILLARS)]

    beats = [
        {
            'story_role': 'hook',
            'scene': tmpl['scene'],
            'pose': 'neutral',
            'camera_motion': 'steady',
            'spoken_text': tmpl['hook_spoken'],
            'badge_text': tmpl['hook_badge'],
            'choices': list(tmpl['choices']),
            'pause_after_sec': 0.5,
        },
        {
            'story_role': 'escalation',
            'scene': tmpl['scene'],
            'pose': 'looking_right',
            'camera_motion': 'steady',
            'spoken_text': tmpl['esc_1'],
            'badge_text': 'The everyday trap',
            'pause_after_sec': 0.25,
        },
        {
            'story_role': 'escalation',
            'scene': tmpl['scene'],
            'pose': 'stressed',
            'camera_motion': 'steady',
            'spoken_text': tmpl['esc_2'],
            'badge_text': 'Where brains miss',
            'pause_after_sec': 0.25,
        },
        {
            'story_role': 'pause',
            'scene': 'thinking_pause',
            'pose': 'thinking',
            'camera_motion': 'steady',
            'spoken_text': '',
            'badge_text': '',
            'pause_after_sec': 0.6,
        },
        {
            'story_role': 'revelation',
            'scene': 'explainer',
            'pose': 'explaining_chart_right',
            'camera_motion': 'steady',
            'spoken_text': tmpl['rev_1'],
            'badge_text': 'Real-dollar proof',
            'chart': {
                'chart_type': 'versus_dossier',
                'side': 'right',
                'title': tmpl['chart_title'],
                'rows': tmpl['chart_rows'],
            },
            'pause_after_sec': 0.25,
        },
        {
            'story_role': 'payoff',
            'scene': tmpl['scene'],
            'pose': 'confident',
            'camera_motion': 'steady',
            'spoken_text': tmpl['payoff'],
            'badge_text': 'Check the total',
            'pause_after_sec': 0.2,
        },
    ]
    return {
        'title': tmpl['title'][:56],
        'description': tmpl['description'],
        'tags': list(tmpl['tags']),
        'margin_rule': tmpl['margin_rule'],
        'topic_pillar': tmpl['pillar'],
        'story_arc': 'everyday_45_55s',
        'beats': beats,
    }


def _check_short_technical_health(video_path: Path, script_data: dict, theme_cfg: dict) -> tuple[bool, str]:
    """Verify deterministic technical gates: 1080x1920 @ 60fps, A/V sync <= 0.12s, non-silent audio, zero bank/country terms."""
    if not video_path.exists() or video_path.stat().st_size < 1024:
        return False, 'Rendered Short MP4 missing or empty.'
    stream = probe_video_stream(video_path)
    target_w, target_h = (theme_cfg.get('visuals') or {}).get('resolution', [1080, 1920])
    target_fps = float((theme_cfg.get('visuals') or {}).get('fps', 60))
    if int(stream.get('width') or 0) != int(target_w) or int(stream.get('height') or 0) != int(target_h):
        return False, f"Resolution mismatch: got {stream.get('width')}x{stream.get('height')}, expected {target_w}x{target_h}."
    fps_val = float(stream.get('fps') or 0.0)
    if target_fps >= 48 and fps_val < target_fps - 1.5:
        return False, f'FPS mismatch: got {fps_val:.2f}, expected {target_fps:.0f}.'
    v_dur = float(stream.get('video_duration_sec') or stream.get('duration_sec') or 0.0)
    a_dur = float(stream.get('audio_duration_sec') or 0.0)
    if v_dur > 0.0 and a_dur > 0.0 and abs(v_dur - a_dur) > 0.12:
        return False, f'A/V sync drift {abs(v_dur - a_dur):.3f}s exceeds 0.12s.'
    audio_stats = _analyze_audio_pauses(video_path)
    if not audio_stats.get('ok') or float(audio_stats.get('median_rms') or 0.0) <= 0.001:
        return False, f"Audio stream silent or invalid: {audio_stats.get('error', 'low RMS')}."
    blob_parts = [
        str(script_data.get('title') or ''),
        str(script_data.get('description') or ''),
        str(script_data.get('margin_rule') or ''),
    ] + [
        f"{b.get('spoken_text', '')} {b.get('badge_text', '')}"
        for b in (script_data.get('beats') or [])
        if isinstance(b, dict)
    ]
    if purity_err := validate_universal_money_math_purity(' '.join(blob_parts)):
        return False, purity_err
    return True, 'OK'


def _episode_teaser_topic(theme_cfg: dict, models_cfg: dict, history_path: Path, plan: dict) -> dict | None:
    """The new long episode's catalog topic, with a fresh brief and the episode title blocked from reuse."""
    try:
        topic = pick_topic(theme_cfg, models_cfg, history_path, planned_topic_id=plan['topic_id'])
    except Exception as exc:  # unknown or retired topic: no teaser this run
        print(f'Episode teaser: topic unavailable ({type(exc).__name__}: {exc})', flush=True)
        return None
    topic['video_brief'] = {**build_video_brief(topic), 'teaser': episode_teaser.brief_line(plan)}
    topic['blocked_titles'] = [t for t in (list(topic.get('blocked_titles') or []) + [plan.get('title', '')]) if t]
    return topic


def _series_part2_topic(theme_cfg: dict, models_cfg: dict, history_path: Path, plan: dict) -> dict | None:
    """The same catalog topic as Part 1, with a fresh brief and Part 1's title and hook blocked from reuse."""
    try:
        topic = pick_topic(theme_cfg, models_cfg, history_path, planned_topic_id=plan['topic_id'])
    except Exception as exc:  # unknown or retired topic: skip Part 2 this run
        print(f'Series: Part 2 topic unavailable ({type(exc).__name__}: {exc})', flush=True)
        return None
    topic['video_brief'] = build_video_brief(topic)
    topic['blocked_titles'] = [plan.get('part1_title', '')]
    topic['blocked_hooks'] = [plan.get('part1_hook', '')]
    return topic


def generate_short_bundle(
    theme_cfg: dict,
    models_cfg: dict,
    bundle_dir: Path,
    *,
    max_qa_retries: int = 4,
    persist_learning: bool = True,
    history_path: Path = Path('memory/history.json'),
    learnings_path: Path = Path('memory/learnings.json'),
    longform_path: Path | None = None,
) -> dict:
    """Generate and QA-verify a 9:16 Short once into bundle_dir without uploading."""
    bundle_dir = Path(bundle_dir)
    bundle_dir.mkdir(parents=True, exist_ok=True)
    video_out = bundle_dir / 'video.mp4'
    meta_out = bundle_dir / 'metadata.json'

    ingest_youtube_analytics(history_path=history_path)
    learnings = run_analyst(history_path, learnings_path, persist=persist_learning)
    assignment = next_experiment(learnings, history_path)
    experiment = None
    trial_id = ''
    slot = None
    if assignment:
        trial_id, slot = assignment
        topic = pick_topic(theme_cfg, models_cfg, history_path, planned_topic_id=slot['topic_id'])
        experiment = {**slot, 'opening_scene': topic['opening_scene']}
        print(f"Retention trial {trial_id}: {slot['id']}", flush=True)

    run_format = two_paths.short_format()
    print(f'Short format for this run: {run_format}', flush=True)
    feedback = None
    script = None
    topic = None
    # Two-part series (engine/agents/series.py): which part this Short is, if any. Retention trials stay single.
    series_plan = short_series.plan_series(history_path) if experiment is None else None
    if series_plan and run_format == two_paths.FORMAT_TWO_PATHS:
        # A two-paths story is complete in itself, so it is never a series part. An owed Part 2 wins the slot
        # (a promise to viewers); a new Part 1 just waits for the next classic slot.
        if series_plan['part'] == 2:
            run_format = two_paths.FORMAT_CLASSIC
            print('Short format for this run: classic (a series Part 2 is owed)', flush=True)
        else:
            series_plan = None
            print('Series: no new Part 1 in a two-paths slot', flush=True)
    # Episode teaser (engine/agents/episode_teaser.py): the first Short after a new long episode goes live
    # works a decision from that episode's topic. An owed Part 2 still goes first; a teaser replaces a new Part 1.
    teaser_plan = None
    if experiment is None and not (series_plan and series_plan['part'] == 2):
        teaser_plan = episode_teaser.plan_teaser(
            longform_path if longform_path is not None else Path(history_path).parent / 'longform.json',
            history_path,
            allowed_topic_ids=(theme_cfg.get('topic') or {}).get('story_topics'),
        )
        if teaser_plan:
            series_plan = None
            print(f"Episode teaser: this Short teases {teaser_plan['video_id']} ({teaser_plan['topic_id']})", flush=True)
    if series_plan:
        print(f"Series: this Short is planned as Part {series_plan['part']}", flush=True)
    topic_series: dict[int, dict] = {}
    topic_teaser: dict[int, dict] = {}
    attempted_topics: set[str] = set()
    stage_failures: dict[str, int] = {}
    candidates: list[dict] = []
    best_script: dict | None = None
    best_topic: dict | None = None
    # The critic's real rejection of best_script, if any. Kept apart from later
    # attempts' reasons (e.g. "writer returned empty beats") so a rejected script
    # is never shipped just because every writer was down when we tried to fix it.
    best_rejection: str | None = None
    render_attempts = 0
    max_render_attempts = 1

    with TemporaryDirectory(prefix='marginofmath-candidates-') as cand_root:
        cand_dir = Path(cand_root)

        def _prepare_and_render_candidate(
            cand_script: dict,
            cand_topic: dict,
            *,
            approved: bool,
            review_reason: str,
            critic_rejected: bool = False,
        ) -> bool:
            nonlocal render_attempts, feedback
            repaired = repair_short_script(cand_script, theme_cfg, experiment=experiment)
            # label it Part 1 / Part 2 before rendering, so the video shows the part
            repaired = short_series.attach(repaired, topic_series.get(id(cand_topic)))
            repaired = episode_teaser.attach(repaired, topic_teaser.get(id(cand_topic)))
            for beat in repaired.get('beats') or []:
                if not isinstance(beat, dict):
                    continue
                beat.pop('bag_offers', None)
                if beat.get('chart'):
                    beat['chart'].pop('receipt', None)
                elif str(beat.get('pose') or '').startswith('explaining_chart_'):
                    beat['pose'] = 'explaining'
            if experiment and experiment.get('bag_offers'):
                for beat in repaired['beats']:
                    beat['bag_offers'] = experiment['bag_offers']
            if experiment and experiment.get('receipt'):
                proof = next((beat for beat in repaired['beats'] if beat.get('story_role') == 'revelation'), None)
                if proof and isinstance(proof.get('chart'), dict):
                    proof['chart']['receipt'] = experiment['receipt']

            alt_recipes = ('comparison_cards', 'receipt_breakdown', 'animated_curve', 'shelf_props')
            cur_recipe = repaired.get('visual_recipe') or cand_topic.get('target_visual_recipe')
            for director_try in range(2):
                repaired['beats'] = direct(
                    theme_cfg,
                    models_cfg,
                    repaired['beats'],
                    'short',
                    visual_recipe=cur_recipe,
                )
                pre_gate = evaluate_director_gate(theme_cfg, repaired, check_media=False)
                if pre_gate.passed:
                    break
                feedback = '; '.join(pre_gate.reasons)
                stage_failures[feedback] = stage_failures.get(feedback, 0) + 1
                if stage_failures[feedback] >= 2:
                    record_learned_rule(
                        f'Recurring {pre_gate.failing_stage} gate failure',
                        feedback,
                        scope=pre_gate.scope,
                    )
                print(f'Director gate ({pre_gate.failing_stage}): {feedback}', flush=True)
                if pre_gate.failing_stage == 'director' and director_try == 0:
                    cur_recipe = next((r for r in alt_recipes if r != cur_recipe), cur_recipe)
                    for b in repaired['beats']:
                        if isinstance(b, dict) and b.get('story_role') == 'escalation':
                            b['pose'] = 'explaining' if b.get('pose') != 'explaining' else 'looking_right'
                            break

            from engine.weekly_episode import align_spoken_vs_chart_metrics

            align_spoken_vs_chart_metrics(repaired.get('beats') or [])

            if render_attempts >= max_render_attempts:
                return False

            with TemporaryDirectory(prefix='marginofmath-') as temp:
                work_dir = Path(temp)
                print('Rendering Short narration and video.', flush=True)
                tele_work = work_dir / 'telemetry.json'
                try:
                    video_path = render_short(theme_cfg, repaired, work_dir, telemetry_path=tele_work)
                except PacingError as exc:
                    feedback = str(exc)
                    print(f'Audio pacing: {feedback}', flush=True)
                    return False
                render_attempts += 1

                gate = evaluate_director_gate(theme_cfg, repaired, video_path=video_path, check_media=True)
                tech_ok, tech_reason = _check_short_technical_health(video_path, repaired, theme_cfg)
                if not gate.passed:
                    feedback = '; '.join(gate.reasons)
                    stage_failures[feedback] = stage_failures.get(feedback, 0) + 1
                    if stage_failures[feedback] >= 2:
                        record_learned_rule(
                            f'Recurring {gate.failing_stage} render gate failure',
                            feedback,
                            scope=gate.scope,
                        )
                    print(f'Render gate ({gate.failing_stage}): {feedback}', flush=True)

                score = (
                    (100 if gate.passed else 0)
                    + (50 if approved else 0)
                    + (30 if tech_ok else -100)
                    - 5 * len(gate.reasons)
                )
                slot_dir = cand_dir / f'cand_{len(candidates)}'
                slot_dir.mkdir(parents=True, exist_ok=True)
                cand_mp4 = slot_dir / 'video.mp4'
                copyfile(video_path, cand_mp4)
                cand_tele = slot_dir / 'telemetry.json'
                if tele_work.exists():
                    copyfile(tele_work, cand_tele)
                candidates.append({
                    'score': score,
                    'approved': approved,
                    'gate_passed': gate.passed,
                    'tech_ok': tech_ok,
                    'tech_reason': tech_reason,
                    'reason': '; '.join(gate.reasons) if gate.reasons else review_reason,
                    'review_reason': review_reason,
                    'critic_rejected': bool(critic_rejected and not approved),
                    'script': repaired,
                    'topic': cand_topic,
                    'video_path': cand_mp4,
                    'telemetry_path': cand_tele if cand_tele.exists() else None,
                })
                return bool(approved and gate.passed)

        force_new_topic = False
        for attempt in range(max_qa_retries):
            # An obvious idea is a topic problem, not a wording problem: move on instead of revising it.
            if experiment is None and (attempt % 2 == 0 or force_new_topic):
                force_new_topic = False
                part2_topic = None
                if series_plan and series_plan['part'] == 2 and attempt == 0:
                    part2_topic = _series_part2_topic(theme_cfg, models_cfg, history_path, series_plan)
                if teaser_plan and attempt == 0:
                    part2_topic = _episode_teaser_topic(theme_cfg, models_cfg, history_path, teaser_plan)
                    if part2_topic is not None:
                        topic_teaser[id(part2_topic)] = teaser_plan
                if part2_topic is not None:
                    topic = part2_topic
                else:
                    try:
                        topic = pick_topic(
                            theme_cfg=theme_cfg,
                            models_cfg=models_cfg,
                            history_path=history_path,
                            exclude_ids=attempted_topics,
                        )
                    except Exception as exc:
                        print(f'[Script] Topic picker fallback ({type(exc).__name__}): {exc}', flush=True)
                        topic = {
                            'id': 'money-math-fallback',
                            'bucket': 'Behavioral Money Math',
                            'topic_pillar': 'fee_drag',
                            'opening_scene': 'grocery_aisle',
                        }
                if series_plan and (series_plan['part'] == 1 or topic.get('id') == series_plan.get('topic_id')):
                    if isinstance(topic.get('video_brief'), dict):
                        topic['video_brief'] = {**topic['video_brief'], 'series': short_series.brief_line(series_plan)}
                        topic_series[id(topic)] = series_plan
                attempted_topics.add(topic['id'])
                feedback = None
                script = None
            # Two tries at a two-paths story; after that the slot falls back to a classic Short so it still ships.
            if experiment is None and run_format == two_paths.FORMAT_TWO_PATHS and attempt < 2:
                topic['short_format'] = run_format
                if isinstance(topic.get('video_brief'), dict):
                    topic['video_brief']['story_format'] = two_paths.BRIEF_NOTE
            elif topic.get('short_format') == two_paths.FORMAT_TWO_PATHS:
                print('Short format: falling back to classic after two two-paths tries', flush=True)
                topic.pop('short_format', None)
                if isinstance(topic.get('video_brief'), dict):
                    topic['video_brief'].pop('story_format', None)
            print(f"Attempt {attempt + 1}/{max_qa_retries}, topic {topic['id']}", flush=True)
            is_story_mode = experiment is None
            approved = False
            reason = ''
            try:
                script = write_script(
                    theme_cfg,
                    models_cfg,
                    topic,
                    feedback,
                    previous_script=script,
                    experiment=experiment,
                    story_mode=is_story_mode,
                )
                if isinstance(script, dict) and script.get('beats'):
                    script = repair_short_script(script, theme_cfg, experiment=experiment)
                    best_script = script
                    best_topic = topic
                    best_rejection = None
                    approved, reason = critique_script(
                        theme_cfg,
                        models_cfg,
                        script,
                        experiment=experiment,
                        story_mode=is_story_mode,
                        brief=(topic or {}).get('video_brief'),
                    )
                    best_rejection = None if approved else (reason if is_real_review_rejection(reason) else None)
                else:
                    reason = 'Script writer returned empty beats.'
            except Exception as exc:
                reason = str(exc)
                print(f'Transient agent error on attempt {attempt + 1}/{max_qa_retries}: {exc}', flush=True)

            if not approved:
                feedback = reason
                force_new_topic = obviousness_gate.is_obvious_reason(reason)
                print(f'Script review: {reason}', flush=True)
                if attempt + 1 < max_qa_retries:
                    continue

            cand_to_render = script if (isinstance(script, dict) and script.get('beats')) else best_script
            cand_topic = topic if (cand_to_render is script) else (best_topic or topic)
            if cand_to_render is None:
                print('[Script] External LLMs unavailable; using deterministic Short money math fallback.', flush=True)
                cand_to_render = build_deterministic_short_script(cand_topic)
                # A fixed fallback script cannot answer a Part 1 question, so it never ships as part of a series.
                cand_topic = dict(cand_topic) if cand_topic else None
                cand_topic = cand_topic or {'id': 'money-math-fallback', 'bucket': 'Behavioral Money Math', 'topic_pillar': cand_to_render.get('topic_pillar', 'fee_drag')}

            if cand_to_render is script:
                cand_rejected = (not approved) and is_real_review_rejection(reason)
                cand_reason = reason
            elif cand_to_render is best_script:
                cand_rejected = best_rejection is not None
                cand_reason = best_rejection or reason
            else:
                cand_rejected = False
                cand_reason = reason
            if _prepare_and_render_candidate(
                cand_to_render,
                cand_topic,
                approved=approved and cand_to_render is script,
                review_reason=cand_reason,
                critic_rejected=cand_rejected,
            ):
                break
            if render_attempts >= max_render_attempts:
                break

        if not candidates and best_script is not None:
            _prepare_and_render_candidate(
                best_script,
                best_topic or topic or {},
                approved=False,
                review_reason=best_rejection or feedback or 'fallback',
                critic_rejected=best_rejection is not None,
            )

        tech_candidates = [c for c in candidates if c['tech_ok']]
        if not tech_candidates:
            reasons = '; '.join(c['tech_reason'] for c in candidates) or feedback or 'no valid Short rendered'
            raise RuntimeError(f'Short failed deterministic technical checks: {reasons}')

        chosen = max(tech_candidates, key=lambda c: c['score'])
        hold, hold_reason = should_hold_short(chosen)
        if hold:
            raise ShortHeldForReview(hold_reason)
        if not (chosen['approved'] and chosen['gate_passed']):
            print(
                f"WARNING: Shipping highest-scoring Short candidate (score={chosen['score']}, "
                f"tech_ok=True, note={chosen['reason']})",
                flush=True,
            )
        copyfile(chosen['video_path'], video_out)
        if chosen['telemetry_path'] is not None and chosen['telemetry_path'].exists():
            copyfile(chosen['telemetry_path'], bundle_dir / 'telemetry.json')
        script = chosen['script']
        topic = chosen['topic']
        if script.get('series'):
            print(f"Series: shipping as Part {script['series']['part']}", flush=True)

    metadata = {
        'version': 1,
        'content_mode': 'short',
        'video_format': 'short',
        'sample': False,
        'created_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'script': script,
        'topic': topic,
        'assignment': {'trial_id': trial_id, 'slot': slot} if assignment else None,
        'video_file': 'video.mp4',
        'thumbnail_file': '',
    }
    meta_out.write_text(json.dumps(metadata, indent=2) + '\n', encoding='utf-8')
    return metadata


def run_pipeline(
    theme_cfg: dict,
    models_cfg: dict,
    max_qa_retries: int = 4,
    *,
    preview_path: Path | None = None,
    platforms: str = 'youtube',
    bundle_dir: Path | None = None,
    generate_only: bool = False,
    publish_only: bool = False,
    archive_dir: Path | None = None,
) -> dict:
    """Generate a Short once (unless publish_only) and hand off to decoupled platform publishers."""
    from engine.archive import archive_bundle
    from engine.pipeline import (
        VALID_PLATFORMS,
        finalize_bundle_state,
        publish_bundle_parallel,
    )

    if platforms not in VALID_PLATFORMS:
        raise ValueError(f'Unsupported platforms={platforms!r}; expected one of {VALID_PLATFORMS}.')

    effective_platforms = 'none' if (preview_path is not None or generate_only) else platforms
    if publish_only:
        if bundle_dir is None:
            raise ValueError('publish_only=True requires bundle_dir.')
        meta_path = Path(bundle_dir) / 'metadata.json'
        if not meta_path.exists():
            raise FileNotFoundError(f'Missing bundle metadata at {meta_path}')
        bundle_meta = json.loads(meta_path.read_text(encoding='utf-8'))
        results = publish_bundle_parallel(Path(bundle_dir), platforms=effective_platforms, theme_cfg=theme_cfg)
        finalize_bundle_state(Path(bundle_dir), results, archive_dir=archive_dir)
        return {'bundle': bundle_meta, 'results': results}

    if bundle_dir is not None:
        target_dir = Path(bundle_dir)
        bundle_meta = generate_short_bundle(
            theme_cfg,
            models_cfg,
            target_dir,
            max_qa_retries=max_qa_retries,
            persist_learning=(effective_platforms != 'none'),
        )
        if archive_dir is not None:
            archive_bundle(target_dir, archive_dir=archive_dir)
        if preview_path is not None:
            preview_path.parent.mkdir(parents=True, exist_ok=True)
            copyfile(target_dir / 'video.mp4', preview_path)
            print(f'Preview rendered: {preview_path}')
            return {'bundle': bundle_meta, 'results': {}}
        if effective_platforms == 'none' or generate_only:
            return {'bundle': bundle_meta, 'results': {}}
        results = publish_bundle_parallel(target_dir, platforms=effective_platforms, theme_cfg=theme_cfg)
        finalize_bundle_state(target_dir, results, archive_dir=archive_dir)
        return {'bundle': bundle_meta, 'results': results}

    with TemporaryDirectory(prefix='marginofmath-bundle-') as temp:
        target_dir = Path(temp)
        bundle_meta = generate_short_bundle(
            theme_cfg,
            models_cfg,
            target_dir,
            max_qa_retries=max_qa_retries,
            persist_learning=(effective_platforms != 'none'),
        )
        if archive_dir is not None:
            archive_bundle(target_dir, archive_dir=archive_dir)
        if preview_path is not None:
            preview_path.parent.mkdir(parents=True, exist_ok=True)
            copyfile(target_dir / 'video.mp4', preview_path)
            print(f'Preview rendered: {preview_path}')
            return {'bundle': bundle_meta, 'results': {}}
        if effective_platforms == 'none' or generate_only:
            return {'bundle': bundle_meta, 'results': {}}
        results = publish_bundle_parallel(target_dir, platforms=effective_platforms, theme_cfg=theme_cfg)
        finalize_bundle_state(target_dir, results, archive_dir=archive_dir)
        return {'bundle': bundle_meta, 'results': results}
