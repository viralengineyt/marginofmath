from datetime import datetime, timezone
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

from engine.agents.analyst_agent import next_experiment, run_analyst
from engine.agents.critic_agent import critique_script
from engine.agents.director_agent import direct
from engine.agents.editor_agent import render_short
from engine.agents.qa_agent import inspect_video
from engine.agents.script_agent import write_script
from engine.agents.topic_agent import pick_topic
from engine.agents.uploader_agent import upload_video
from engine.renderer.audio_mixer import PacingError


def run_pipeline(
    theme_cfg: dict, models_cfg: dict, max_qa_retries: int = 4, *,
    preview_path: Path | None = None,
) -> None:
    history_path = Path('memory/history.json')
    learnings_path = Path('memory/learnings.json')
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
    for attempt in range(max_qa_retries):
        if experiment is None and attempt % 2 == 0:
            topic = pick_topic(theme_cfg=theme_cfg, models_cfg=models_cfg, history_path=history_path,
                               exclude_ids=attempted_topics)
            attempted_topics.add(topic['id'])
            feedback = None
            script = None
        print(f"Attempt {attempt + 1}/{max_qa_retries}, topic {topic['id']}", flush=True)
        script = write_script(theme_cfg, models_cfg, topic, feedback, previous_script=script,
                              experiment=experiment)
        approved, reason = critique_script(theme_cfg, models_cfg, script, experiment=experiment)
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
        script["beats"] = direct(theme_cfg, models_cfg, script["beats"], "short")
        with TemporaryDirectory(prefix='marginofmath-') as temp:
            work_dir = Path(temp)
            print('Script approved. Rendering narration and video.', flush=True)
            try:
                video_path = render_short(theme_cfg, script, work_dir)
            except PacingError as exc:
                feedback = str(exc)
                print(f'Audio pacing: {feedback}', flush=True)
                continue
            ok, reason = inspect_video(video_path, theme_cfg)
            if not ok:
                feedback = f'Render QA issue: {reason}'
                print(feedback, flush=True)
                continue
            if preview_path is not None:
                preview_path.parent.mkdir(parents=True, exist_ok=True)
                copyfile(video_path, preview_path)
                print(f'Preview rendered: {preview_path}')
                return
            record = upload_video(video_path, script, theme_cfg)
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
