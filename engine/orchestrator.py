from datetime import datetime, timezone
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
from engine.agents.script_agent import write_script
from engine.agents.topic_agent import pick_topic
from engine.renderer.audio_mixer import PacingError


def generate_short_bundle(
    theme_cfg: dict,
    models_cfg: dict,
    bundle_dir: Path,
    *,
    max_qa_retries: int = 4,
    persist_learning: bool = True,
    history_path: Path = Path('memory/history.json'),
    learnings_path: Path = Path('memory/learnings.json'),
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

    feedback = None
    script = None
    attempted_topics: set[str] = set()
    stage_failures: dict[str, int] = {}

    for attempt in range(max_qa_retries):
        if experiment is None and attempt % 2 == 0:
            topic = pick_topic(
                theme_cfg=theme_cfg,
                models_cfg=models_cfg,
                history_path=history_path,
                exclude_ids=attempted_topics,
            )
            attempted_topics.add(topic['id'])
            feedback = None
            script = None
        print(f"Attempt {attempt + 1}/{max_qa_retries}, topic {topic['id']}", flush=True)
        is_story_mode = experiment is None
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
            approved, reason = critique_script(
                theme_cfg,
                models_cfg,
                script,
                experiment=experiment,
                story_mode=is_story_mode,
            )
        except RuntimeError as exc:
            feedback = str(exc)
            print(f'Transient agent error on attempt {attempt + 1}/{max_qa_retries}: {exc}', flush=True)
            if attempt + 1 >= max_qa_retries:
                raise
            continue
        if not approved:
            feedback = reason
            print(f'Script review: {reason}', flush=True)
            continue

        # Prop payloads are trusted theme data; the writer supplies only the chart schema.
        for beat in script['beats']:
            beat.pop('bag_offers', None)
            if beat.get('chart'):
                beat['chart'].pop('receipt', None)
            elif str(beat.get('pose') or '').startswith('explaining_chart_'):
                beat['pose'] = 'explaining'
        if experiment and experiment.get('bag_offers'):
            for beat in script['beats']:
                beat['bag_offers'] = experiment['bag_offers']
        if experiment and experiment.get('receipt'):
            proof = next(beat for beat in script['beats'] if beat['story_role'] == 'revelation')
            if isinstance(proof.get('chart'), dict):
                proof['chart']['receipt'] = experiment['receipt']

        # Selective stage loop-back (max 2 retries per failing stage: director or renderer).
        video_ready = False
        alt_recipes = ('comparison_cards', 'receipt_breakdown', 'animated_curve', 'shelf_props')
        cur_recipe = script.get('visual_recipe') or topic.get('target_visual_recipe')
        for director_try in range(2):
            script['beats'] = direct(
                theme_cfg,
                models_cfg,
                script['beats'],
                'short',
                visual_recipe=cur_recipe,
            )
            pre_gate = evaluate_director_gate(theme_cfg, script, check_media=False)
            if not pre_gate.passed:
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
                    for b in script['beats']:
                        if isinstance(b, dict) and b.get('story_role') == 'escalation':
                            b['pose'] = 'explaining' if b.get('pose') != 'explaining' else 'looking_right'
                            break
                    continue
                break

            with TemporaryDirectory(prefix='marginofmath-') as temp:
                work_dir = Path(temp)
                print('Script approved. Rendering narration and video.', flush=True)
                render_passed = False
                for render_try in range(2):
                    try:
                        tele_work = work_dir / 'telemetry.json'
                        video_path = render_short(theme_cfg, script, work_dir, telemetry_path=tele_work)
                    except PacingError as exc:
                        feedback = str(exc)
                        print(f'Audio pacing: {feedback}', flush=True)
                        break
                    gate = evaluate_director_gate(theme_cfg, script, video_path=video_path, check_media=True)
                    if gate.passed:
                        render_passed = True
                        break
                    feedback = '; '.join(gate.reasons)
                    stage_failures[feedback] = stage_failures.get(feedback, 0) + 1
                    if stage_failures[feedback] >= 2:
                        record_learned_rule(
                            f'Recurring {gate.failing_stage} render gate failure',
                            feedback,
                            scope=gate.scope,
                        )
                    print(f'Render gate ({gate.failing_stage}): {feedback}', flush=True)
                    if gate.failing_stage != 'renderer' or render_try == 1:
                        break
                if not render_passed:
                    break
                copyfile(video_path, video_out)
                if (work_dir / 'telemetry.json').exists():
                    copyfile(work_dir / 'telemetry.json', bundle_dir / 'telemetry.json')
                video_ready = True
            break
        if video_ready:
            break
    else:
        raise RuntimeError(f'No script passed review and render QA: {feedback or "no attempts configured"}')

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
