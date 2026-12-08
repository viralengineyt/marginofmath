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
from engine.agents.script_memory import record_recent_script
from engine.agents.topic_agent import pick_topic
from engine.agents.uploader_agent import upload_video
from engine.renderer.audio_mixer import PacingError


def run_pipeline(
    theme_cfg: dict, models_cfg: dict, max_qa_retries: int = 4, *,
    preview_path: Path | None = None,
) -> None:
    history_path = Path('memory/history.json')
    learnings_path = Path('memory/learnings.json')
    ingest_youtube_analytics(history_path=history_path)
    learnings = run_analyst(history_path, learnings_path, persist=preview_path is None)
    assignment = next_experiment(learnings, history_path)
    experiment = None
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
            topic = pick_topic(theme_cfg=theme_cfg, models_cfg=models_cfg, history_path=history_path,
                               exclude_ids=attempted_topics)
            attempted_topics.add(topic['id'])
            feedback = None
            script = None
        print(f"Attempt {attempt + 1}/{max_qa_retries}, topic {topic['id']}", flush=True)
        is_story_mode = experiment is None
        try:
            script = write_script(theme_cfg, models_cfg, topic, feedback, previous_script=script,
                                  experiment=experiment, story_mode=is_story_mode)
            approved, reason = critique_script(theme_cfg, models_cfg, script, experiment=experiment,
                                               story_mode=is_story_mode)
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
        if experiment and experiment.get('bag_offers'):
            for beat in script['beats']:
                beat['bag_offers'] = experiment['bag_offers']
        if experiment and experiment.get('receipt'):
            proof = next(beat for beat in script['beats'] if beat['story_role'] == 'revelation')
            proof['chart']['receipt'] = experiment['receipt']

        # Selective stage loop-back (max 2 retries per failing stage: director or renderer).
        video_ready = False
        for director_try in range(2):
            script["beats"] = direct(
                theme_cfg, models_cfg, script["beats"], "short",
                visual_recipe=script.get('visual_recipe') or topic.get('target_visual_recipe'),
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
                    continue
                break

            with TemporaryDirectory(prefix='marginofmath-') as temp:
                work_dir = Path(temp)
                print('Script approved. Rendering narration and video.', flush=True)
                render_passed = False
                for render_try in range(2):
                    try:
                        video_path = render_short(theme_cfg, script, work_dir)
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
                if preview_path is not None:
                    preview_path.parent.mkdir(parents=True, exist_ok=True)
                    copyfile(video_path, preview_path)
                    print(f'Preview rendered: {preview_path}')
                    return
                record_recent_script(script, topic=topic, video_format='short', history_path=history_path)
                record = upload_video(video_path, script, theme_cfg, video_format='short', topic=topic)
                video_ready = True
            break
        if video_ready:
            break
    else:
        raise RuntimeError(f'No script passed review and render QA: {feedback or "no attempts configured"}')

    record.update(
        created_at=datetime.now(timezone.utc).isoformat(),
        topic_id=topic['id'],
        bucket=topic['bucket'],
        opening_scene=script['beats'][0]['scene'],
        opening_hook=script['beats'][0]['spoken_text'],
        closing_line=script.get('closing_line', ''),
        scenes_used=[beat['scene'] for beat in script['beats']],
    )
    if assignment:
        record.update(retention_trial_id=trial_id, retention_slot=slot['id'])
    history = json.loads(history_path.read_text(encoding='utf-8')) if history_path.exists() else []
    history.append(record)
    tmp = history_path.with_suffix('.tmp')
    tmp.write_text(json.dumps(history, indent=2) + '\n', encoding='utf-8')
    tmp.replace(history_path)
