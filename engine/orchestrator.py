import json
from pathlib import Path
import shutil
from engine.agents.analyst_agent import run_analyst
from engine.agents.critic_agent import critique_script
from engine.agents.editor_agent import render_short
from engine.agents.qa_agent import inspect_video
from engine.agents.script_agent import write_script
from engine.agents.topic_agent import pick_topic
from engine.agents.uploader_agent import publish_and_cleanup


def run_pipeline(theme_cfg: dict, models_cfg: dict, max_qa_retries: int = 3) -> None:
    history_path = Path("memory/history.json")
    learnings_path = Path("memory/learnings.json")
    work_dir = Path("/tmp/marginofmath_run")

    learnings = run_analyst(history_path=history_path, learnings_path=learnings_path)
    topic = pick_topic(theme_cfg=theme_cfg, models_cfg=models_cfg, history_path=history_path, learnings=learnings)

    script_data: dict | None = None
    feedback: str | None = None
    for _ in range(3):
        candidate = write_script(theme_cfg=theme_cfg, models_cfg=models_cfg, topic=topic, feedback=feedback)
        approved, reason = critique_script(theme_cfg=theme_cfg, models_cfg=models_cfg, script_data=candidate)
        if approved:
            script_data = candidate
            break
        feedback = reason

    if script_data is None:
        script_data = candidate  # type: ignore[possibly-undefined]

    video_path: Path | None = None
    for _ in range(max_qa_retries):
        if work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)
        video_path = render_short(theme_cfg=theme_cfg, script_data=script_data, work_dir=work_dir)
        ok, qa_reason = inspect_video(video_path)
        if ok:
            break
        script_data = write_script(
            theme_cfg=theme_cfg,
            models_cfg=models_cfg,
            topic=topic,
            feedback=f"Render QA issue: {qa_reason}",
        )

    assert video_path is not None
    record = publish_and_cleanup(video_path=video_path, script_data=script_data, theme_cfg=theme_cfg, work_dir=work_dir)
    record["bucket"] = topic.get("bucket", "")
    record["scenes_used"] = [b.get("scene", "") for b in script_data.get("beats", []) if b.get("scene")]

    history = json.loads(history_path.read_text(encoding="utf-8")) if history_path.exists() else []
    history.append(record)
    history_path.write_text(json.dumps(history, indent=2) + "\n", encoding="utf-8")
