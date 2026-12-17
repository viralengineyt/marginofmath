"""10-Agent open-weight agentic video studio (inspired by dataaimentor/guides).

Agents:
  1. supervisor        - initializes budget/telemetry and coordinates stage handoffs
  2. topic_scout       - picks non-repeating everyday US/UK money topics across 6 pillars
  3. research_analyst  - grounds the scenario with concrete consumer math & retention context
  4. hook_specialist   - crafts/validates Frame-1 dollar/rate clash hooks (0.0-2.0s)
  5. scriptwriter      - writes 45-55s story-arc script via open-weight models
  6. editorial_critic  - audits math, word count, zero meta-stamps, and single-takeaway endings
  7. art_director      - assigns visual recipe, Finley poses, and Center->Left->Center motion
  8. video_producer    - renders 1080x1920 Warm Editorial Ivory MP4 with #E0A938 gold captions
  9. video_qa          - enforces Director Gate + FFprobe media & full-bleed ivory QA
 10. flow_monitor      - audits events.jsonl for failed/skipped stages and generates digest
"""
from __future__ import annotations

from argparse import ArgumentParser
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import time
from typing import Any, Iterator

from engine.agents.analyst_agent import next_experiment, run_analyst
from engine.agents.analytics_ingestion import ingest_youtube_analytics
from engine.agents.critic_agent import critique_script
from engine.agents.director_agent import direct
from engine.agents.director_gate import evaluate_director_gate, record_learned_rule
from engine.agents.editor_agent import render_short
from engine.agents.qa_agent import inspect_video
from engine.agents.script_agent import write_script
from engine.agents.script_packaging_rules import validate_hook_opening
from engine.agents.strategy_store import atomic_write_text
from engine.agents.topic_agent import pick_topic
from engine.llm_client import generate_json
from engine.mcp.client import MCPConnectorManager
from engine.mcp.connectors import BrowserResearchConnector
from engine.pipeline import DEFAULT_SAMPLE_SHORT_SCRIPT, load_theme_and_models
from engine.renderer.audio_mixer import PacingError

AGENT_REGISTRY: tuple[dict[str, str], ...] = (
    {'id': 'supervisor', 'role': 'Batch coordinator, budget guard, and state handoff'},
    {'id': 'topic_scout', 'role': 'Selects non-repeating topics across 6 money pillars'},
    {'id': 'research_analyst', 'role': 'Synthesizes retention insights and concrete US/UK math stakes'},
    {'id': 'hook_specialist', 'role': 'Optimizes Frame-1 dollar/rate clash opening hooks'},
    {'id': 'scriptwriter', 'role': 'Drafts 45-55s story-arc scripts using open-weight LLMs'},
    {'id': 'editorial_critic', 'role': 'Validates math consistency, zero meta-stamps, and endings'},
    {'id': 'art_director', 'role': 'Plans visual recipes, Finley poses, and Center->Left->Center motion'},
    {'id': 'video_producer', 'role': 'Renders 1080x1920 Warm Editorial Ivory MP4 with gold captions'},
    {'id': 'video_qa', 'role': 'Enforces Director Gate, safe-zone, contrast, and media QA'},
    {'id': 'flow_monitor', 'role': 'Audits agent telemetry for failed/skipped stages and provider health'},
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _append_event(events_path: Path, event: dict[str, Any]) -> None:
    events_path.parent.mkdir(parents=True, exist_ok=True)
    with events_path.open('a', encoding='utf-8') as fh:
        fh.write(json.dumps(event, ensure_ascii=False) + '\n')


def read_studio_events(events_path: Path) -> list[dict[str, Any]]:
    if not events_path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in events_path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                rows.append(obj)
        except json.JSONDecodeError:
            continue
    return rows


@contextmanager
def track_agent(
    events_path: Path,
    agent_id: str,
    stage: str,
    *,
    subject: str = '',
) -> Iterator[dict[str, Any]]:
    """Record start/finish/error telemetry for a single agent invocation."""
    t0 = time.monotonic()
    rec: dict[str, Any] = {
        'agent': agent_id,
        'stage': stage,
        'subject': subject,
        'started': _utc_now(),
        'status': 'ok',
        'detail': '',
        'error': '',
    }
    try:
        yield rec
    except Exception as exc:
        rec['status'] = 'failed'
        rec['error'] = str(exc)[:300]
        raise
    finally:
        rec['finished'] = _utc_now()
        rec['seconds'] = round(time.monotonic() - t0, 3)
        _append_event(events_path, rec)


def run_plan_stage(
    work_dir: Path,
    *,
    palette: str | None = None,
    sample: bool = False,
    persist_learning: bool = False,
    history_path: Path = Path('memory/history.json'),
    learnings_path: Path = Path('memory/learnings.json'),
) -> dict[str, Any]:
    """Agents 1-3: supervisor -> topic_scout -> research_analyst."""
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    events_path = work_dir / 'events.jsonl'
    theme_name, theme_cfg, models_cfg = load_theme_and_models(palette=palette)

    with track_agent(events_path, 'supervisor', 'init', subject=theme_name) as sup:
        sup['detail'] = f'sample={sample}, agents={len(AGENT_REGISTRY)}'

    if sample:
        with track_agent(events_path, 'topic_scout', 'select_topic', subject='unit-price-sample') as ts:
            topic = {
                'id': 'unit-price-sample',
                'bucket': 'Unit Price & Shrinkflation',
                'topic_pillar': 'unit_price_math',
                'idea': 'Why the Giant Pack Can Cost More Per Gram',
                'opening_scene': 'grocery_aisle',
            }
            ts['detail'] = 'sample_topic'
        with track_agent(events_path, 'research_analyst', 'ground_math', subject=topic['id']) as ra:
            research_brief = {
                'concrete_stake': '$6 for 300 g ($2.00/100 g) vs $10 for 400 g ($2.50/100 g)',
                'audience': 'US and UK everyday shoppers',
            }
            ra['detail'] = 'sample_math_grounded'
        plan = {
            'theme_name': theme_name,
            'palette': None if palette in (None, '', 'default') else palette,
            'sample': True,
            'topic': topic,
            'experiment': None,
            'assignment': None,
            'research_brief': research_brief,
        }
        atomic_write_text(work_dir / 'plan.json', json.dumps(plan, indent=2) + '\n')
        return plan

    mcp_mgr = MCPConnectorManager()
    mcp_ttl = int(mcp_mgr.config.get('analytics_cache_ttl_seconds', 3600))
    with track_agent(events_path, 'research_analyst', 'ingest_analytics', subject=theme_name) as ra:
        ingest_youtube_analytics(
            history_path=history_path,
            cache_ttl_seconds=mcp_ttl,
            mcp_manager=mcp_mgr,
        )
        learnings = run_analyst(history_path, learnings_path, persist=persist_learning)
        assignment = next_experiment(learnings, history_path)
        ra['detail'] = f'assignment={bool(assignment)}, mcp_servers={mcp_mgr.list_available_servers()}'

    experiment = None
    trial_id = ''
    slot = None
    with track_agent(events_path, 'topic_scout', 'select_topic', subject=theme_name) as ts:
        if assignment:
            trial_id, slot = assignment
            topic = pick_topic(theme_cfg, models_cfg, history_path, planned_topic_id=slot['topic_id'])
            experiment = {**slot, 'opening_scene': topic['opening_scene']}
        else:
            topic = pick_topic(theme_cfg=theme_cfg, models_cfg=models_cfg, history_path=history_path)
        ts['subject'] = topic['id']
        ts['detail'] = f"pillar={topic.get('topic_pillar', '')}"

    live_web_context = BrowserResearchConnector(mcp_mgr).search_topic(topic.get('idea', ''))
    plan = {
        'theme_name': theme_name,
        'palette': None if palette in (None, '', 'default') else palette,
        'sample': False,
        'topic': topic,
        'experiment': experiment,
        'assignment': {'trial_id': trial_id, 'slot': slot} if assignment else None,
        'research_brief': {
            'idea': topic.get('idea', ''),
            'scenario': topic.get('scenario', ''),
            'math_insight': topic.get('math_insight', ''),
            'live_web_context': live_web_context,
        },
    }
    atomic_write_text(work_dir / 'plan.json', json.dumps(plan, indent=2) + '\n')
    return plan


def run_produce_stage(
    work_dir: Path,
    bundle_dir: Path,
    *,
    max_qa_retries: int = 5,
    archive_dir: Path | None = None,
    archive_retention_days: int = 3,
) -> dict[str, Any]:
    """Agents 4-9: hook_specialist -> scriptwriter -> editorial_critic -> art_director -> video_producer -> video_qa."""
    work_dir = Path(work_dir)
    bundle_dir = Path(bundle_dir)
    bundle_dir.mkdir(parents=True, exist_ok=True)
    events_path = work_dir / 'events.jsonl'
    plan = json.loads((work_dir / 'plan.json').read_text(encoding='utf-8'))
    _, theme_cfg, models_cfg = load_theme_and_models(palette=plan.get('palette'))
    topic = plan['topic']
    experiment = plan.get('experiment')

    if plan.get('sample'):
        script = dict(DEFAULT_SAMPLE_SHORT_SCRIPT)
        with track_agent(events_path, 'hook_specialist', 'validate_hook', subject=topic['id']) as hs:
            err = validate_hook_opening(script['beats'][0]['spoken_text'])
            if err:
                raise RuntimeError(err)
            hs['detail'] = 'sample_hook_verified'
        with track_agent(events_path, 'scriptwriter', 'draft_script', subject=topic['id']) as sw:
            sw['detail'] = 'sample_script_loaded'
        with track_agent(events_path, 'editorial_critic', 'critique_script', subject=topic['id']) as ec:
            ec['detail'] = 'sample_approved'
        with track_agent(events_path, 'art_director', 'direct_visuals', subject=topic['id']) as ad:
            ad['detail'] = 'sample_choreography_locked'
        with TemporaryDirectory(prefix='marginofmath-studio-') as td:
            with track_agent(events_path, 'video_producer', 'render_short', subject=topic['id']) as vp:
                video_path = render_short(theme_cfg, dict(script), Path(td))
                vp['detail'] = str(video_path.name)
            with track_agent(events_path, 'video_qa', 'qa_gate', subject=topic['id']) as vq:
                gate = evaluate_director_gate(
                    theme_cfg, dict(script), video_path=video_path, check_media=True, ignore_fingerprint_history=True,
                )
                if not gate.passed:
                    raise RuntimeError('; '.join(gate.reasons))
                ok, reason = inspect_video(video_path, theme_cfg)
                if not ok:
                    raise RuntimeError(reason)
                vq['detail'] = 'passed'
            copyfile(video_path, bundle_dir / 'video.mp4')
        metadata = {
            'version': 1,
            'content_mode': 'short',
            'video_format': 'short',
            'sample': True,
            'theme_name': plan['theme_name'],
            'palette': plan.get('palette'),
            'created_at': _utc_now(),
            'script': script,
            'topic': topic,
            'assignment': plan.get('assignment'),
            'video_file': 'video.mp4',
            'thumbnail_file': '',
        }
        atomic_write_text(bundle_dir / 'metadata.json', json.dumps(metadata, indent=2) + '\n')
        if archive_dir is not None:
            from engine.archive import archive_bundle

            archive_bundle(bundle_dir, archive_dir=archive_dir, retention_days=archive_retention_days)
        return metadata

    feedback: str | None = None
    script: dict[str, Any] | None = None
    hook_hint = ''
    with track_agent(events_path, 'hook_specialist', 'craft_hook_options', subject=topic['id']) as hs:
        fast_cfg = models_cfg['agents']['metadata']
        try:
            hook_resp = generate_json(
                prompt=(
                    f"Generate one sharp 4-11 word Frame-1 money-math opening hook with concrete numbers for: "
                    f"{topic.get('idea', topic['id'])}. Return JSON: {{\"hook\": \"...\"}}."
                ),
                model=fast_cfg['primary'],
                fallback_model=fast_cfg.get('fallback'),
                timeout_sec=int(fast_cfg.get('timeout_sec', 45)),
            )
            candidate_hook = str(hook_resp.get('hook') or '').strip()
            if candidate_hook and not validate_hook_opening(candidate_hook):
                hook_hint = candidate_hook
                hs['detail'] = f'hook={hook_hint[:60]}'
            else:
                hs['detail'] = 'fallback_to_scriptwriter_hook'
        except Exception as exc:
            hs['detail'] = f'hook_skipped:{str(exc)[:80]}'

    if hook_hint:
        feedback = f'Prefer opening hook angle: {hook_hint}'

    is_story_mode = experiment is None
    for attempt in range(max_qa_retries):
        with track_agent(events_path, 'scriptwriter', f'draft_attempt_{attempt + 1}', subject=topic['id']) as sw:
            script = write_script(
                theme_cfg, models_cfg, topic, feedback,
                previous_script=script, experiment=experiment, story_mode=is_story_mode,
            )
            sw['detail'] = f"title={script.get('title', '')[:50]}"

        with track_agent(events_path, 'editorial_critic', f'critique_attempt_{attempt + 1}', subject=topic['id']) as ec:
            approved, reason = critique_script(
                theme_cfg, models_cfg, script, experiment=experiment, story_mode=is_story_mode,
            )
            ec['detail'] = 'approved' if approved else f'rejected:{reason[:100]}'
        if not approved:
            feedback = reason
            continue

        with track_agent(events_path, 'art_director', f'direct_attempt_{attempt + 1}', subject=topic['id']) as ad:
            script['beats'] = direct(
                theme_cfg, models_cfg, script['beats'], 'short',
                visual_recipe=script.get('visual_recipe') or topic.get('target_visual_recipe'),
            )
            pre_gate = evaluate_director_gate(theme_cfg, script, check_media=False)
            ad['detail'] = 'pre_gate_ok' if pre_gate.passed else '; '.join(pre_gate.reasons)[:120]
        if not pre_gate.passed:
            feedback = '; '.join(pre_gate.reasons)
            continue

        with TemporaryDirectory(prefix='marginofmath-studio-') as td:
            try:
                with track_agent(events_path, 'video_producer', f'render_attempt_{attempt + 1}', subject=topic['id']) as vp:
                    video_path = render_short(theme_cfg, script, Path(td))
                    vp['detail'] = str(video_path.name)
            except PacingError as exc:
                feedback = str(exc)
                continue

            with track_agent(events_path, 'video_qa', f'qa_attempt_{attempt + 1}', subject=topic['id']) as vq:
                gate = evaluate_director_gate(theme_cfg, script, video_path=video_path, check_media=True)
                if not gate.passed:
                    feedback = '; '.join(gate.reasons)
                    vq['detail'] = f'failed:{feedback[:120]}'
                    record_learned_rule(f'Studio {gate.failing_stage} QA rejection', feedback, scope=gate.scope)
                    continue
                vq['detail'] = 'passed'
            copyfile(video_path, bundle_dir / 'video.mp4')
        break
    else:
        raise RuntimeError(f'Agentic studio failed to produce QA-approved Short: {feedback}')

    metadata = {
        'version': 1,
        'content_mode': 'short',
        'video_format': 'short',
        'sample': False,
        'theme_name': plan['theme_name'],
        'palette': plan.get('palette'),
        'created_at': _utc_now(),
        'script': script,
        'topic': topic,
        'assignment': plan.get('assignment'),
        'video_file': 'video.mp4',
        'thumbnail_file': '',
    }
    atomic_write_text(bundle_dir / 'metadata.json', json.dumps(metadata, indent=2) + '\n')
    if archive_dir is not None:
        from engine.archive import archive_bundle

        archive_bundle(bundle_dir, archive_dir=archive_dir, retention_days=archive_retention_days)
    return metadata


def run_flow_monitor(work_dir: Path) -> dict[str, Any]:
    """Agent 10: flow_monitor audits events.jsonl and produces flow_report.json + flow_summary.md."""
    work_dir = Path(work_dir)
    events_path = work_dir / 'events.jsonl'
    events = read_studio_events(events_path)
    with track_agent(events_path, 'flow_monitor', 'audit', subject='studio_run') as fm:
        failed = [e for e in events if e.get('status') == 'failed']
        agents_seen = sorted({str(e.get('agent')) for e in events if e.get('agent')})
        total_sec = round(sum(float(e.get('seconds') or 0.0) for e in events), 2)
        report = {
            'generated_at': _utc_now(),
            'registered_agents': len(AGENT_REGISTRY),
            'agents_executed': agents_seen,
            'event_count': len(events),
            'failed_count': len(failed),
            'failures': [{'agent': e.get('agent'), 'stage': e.get('stage'), 'error': e.get('error')} for e in failed],
            'total_agent_seconds': total_sec,
            'healthy': len(failed) == 0 and len(events) > 0,
        }
        fm['detail'] = f'healthy={report["healthy"]}, events={len(events)}'

    atomic_write_text(work_dir / 'flow_report.json', json.dumps(report, indent=2) + '\n')
    md = [
        '# Agentic Studio Flow Report',
        f'- Agents executed: {len(report["agents_executed"])}/{len(AGENT_REGISTRY)} (`{", ".join(report["agents_executed"])}`)',
        f'- Events: {report["event_count"]} (failures: {report["failed_count"]})',
        f'- Total agent time: {report["total_agent_seconds"]}s',
    ]
    atomic_write_text(work_dir / 'flow_summary.md', '\n'.join(md) + '\n')
    return report


def main() -> None:
    parser = ArgumentParser(description='10-Agent Open-Source Video Studio CLI.')
    sub = parser.add_subparsers(dest='command', required=True)

    p_plan = sub.add_parser('plan', help='Run supervisor, topic_scout, and research_analyst.')
    p_plan.add_argument('--work-dir', type=Path, required=True)
    p_plan.add_argument('--palette', choices=['default', 'warm_ivory', 'cobalt_ivory'], default='default')
    p_plan.add_argument('--sample', action='store_true')
    p_plan.add_argument('--persist-learning', action='store_true')

    p_prod = sub.add_parser('produce', help='Run hook, script, critic, art, producer, and qa agents.')
    p_prod.add_argument('--work-dir', type=Path, required=True)
    p_prod.add_argument('--bundle-dir', type=Path, required=True)
    p_prod.add_argument('--archive-dir', type=Path, default=Path('archive'))
    p_prod.add_argument('--archive-retention-days', type=int, default=3)

    p_audit = sub.add_parser('audit', help='Run flow_monitor audit on events.jsonl.')
    p_audit.add_argument('--work-dir', type=Path, required=True)

    args = parser.parse_args()
    if args.command == 'plan':
        plan = run_plan_stage(
            args.work_dir,
            palette=args.palette,
            sample=args.sample,
            persist_learning=args.persist_learning,
        )
        print(json.dumps({'topic_id': plan['topic']['id'], 'sample': plan['sample']}))
        return
    if args.command == 'produce':
        meta = run_produce_stage(
            args.work_dir,
            args.bundle_dir,
            archive_dir=args.archive_dir,
            archive_retention_days=args.archive_retention_days,
        )
        print(json.dumps({'produced': True, 'title': meta['script'].get('title', '')}))
        return
    if args.command == 'audit':
        report = run_flow_monitor(args.work_dir)
        print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
