from datetime import datetime, timezone
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

from engine.agents.analyst_agent import run_analyst
from engine.agents.critic_agent import critique_script
from engine.agents.editor_agent import render_short
from engine.agents.qa_agent import inspect_video
from engine.agents.script_agent import write_script
from engine.agents.topic_agent import pick_topic
from engine.agents.uploader_agent import upload_video
from engine.renderer.audio_mixer import PacingError


def run_pipeline(
    theme_cfg: dict, models_cfg: dict, max_qa_retries: int = 3, *,
    preview_path: Path | None = None,
) -> None:
    history_path = Path('memory/history.json')
    learnings_path = Path('memory/learnings.json')
    if preview_path is None:
        run_analyst(history_path=history_path, learnings_path=learnings_path)
    topic = pick_topic(theme_cfg=theme_cfg, models_cfg=models_cfg, history_path=history_path)

    feedback = None
    for _ in range(max_qa_retries):
        script = write_script(theme_cfg, models_cfg, topic, feedback)
        approved, reason = critique_script(theme_cfg, models_cfg, script)
        if not approved:
            feedback = reason
            continue
        with TemporaryDirectory(prefix='marginofmath-') as temp:
            work_dir = Path(temp)
            try:
                video_path = render_short(theme_cfg, script, work_dir)
            except PacingError as exc:
                feedback = str(exc)
                continue
            ok, reason = inspect_video(video_path, theme_cfg)
            if not ok:
                feedback = f'Render QA issue: {reason}'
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
        scenes_used=[beat['scene'] for beat in script['beats']],
    )
    history = json.loads(history_path.read_text(encoding='utf-8')) if history_path.exists() else []
    history.append(record)
    tmp = history_path.with_suffix('.tmp')
    tmp.write_text(json.dumps(history, indent=2) + '\n', encoding='utf-8')
    tmp.replace(history_path)
