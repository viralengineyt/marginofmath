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
from engine.agents.script_agent import repair_short_script, write_script
from engine.agents.script_packaging_rules import validate_universal_money_math_purity
from engine.agents.topic_agent import pick_topic
from engine.agents.video_qa_gate import _analyze_audio_pauses, probe_video_stream
from engine.renderer.audio_mixer import PacingError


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
    topic = None
    attempted_topics: set[str] = set()
    stage_failures: dict[str, int] = {}
    candidates: list[dict] = []
    best_script: dict | None = None
    best_topic: dict | None = None
    render_attempts = 0
    max_render_attempts = 2

    with TemporaryDirectory(prefix='marginofmath-candidates-') as cand_root:
        cand_dir = Path(cand_root)

        def _prepare_and_render_candidate(cand_script: dict, cand_topic: dict, *, approved: bool, review_reason: str) -> bool:
            nonlocal render_attempts, feedback
            repaired = repair_short_script(cand_script, theme_cfg, experiment=experiment)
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
                    'script': repaired,
                    'topic': cand_topic,
                    'video_path': cand_mp4,
                    'telemetry_path': cand_tele if cand_tele.exists() else None,
                })
                return bool(approved and gate.passed)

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
                    approved, reason = critique_script(
                        theme_cfg,
                        models_cfg,
                        script,
                        experiment=experiment,
                        story_mode=is_story_mode,
                    )
                else:
                    reason = 'Script writer returned empty beats.'
            except RuntimeError as exc:
                reason = str(exc)
                print(f'Transient agent error on attempt {attempt + 1}/{max_qa_retries}: {exc}', flush=True)

            if not approved:
                feedback = reason
                print(f'Script review: {reason}', flush=True)
                if attempt + 1 < max_qa_retries:
                    continue

            cand_to_render = script if (isinstance(script, dict) and script.get('beats')) else best_script
            cand_topic = topic if (cand_to_render is script) else (best_topic or topic)
            if cand_to_render is None:
                from engine.pipeline import DEFAULT_SAMPLE_SHORT_SCRIPT
                cand_to_render = json.loads(json.dumps(DEFAULT_SAMPLE_SHORT_SCRIPT))
                cand_topic = cand_topic or {'id': 'unit-price-fallback', 'bucket': 'Unit Price & Shrinkflation', 'topic_pillar': 'unit_price_math'}

            if _prepare_and_render_candidate(cand_to_render, cand_topic, approved=approved, review_reason=reason):
                break
            if render_attempts >= max_render_attempts:
                break

        if not candidates and best_script is not None:
            _prepare_and_render_candidate(best_script, best_topic or topic or {}, approved=False, review_reason=feedback or 'fallback')

        tech_candidates = [c for c in candidates if c['tech_ok']]
        if not tech_candidates:
            reasons = '; '.join(c['tech_reason'] for c in candidates) or feedback or 'no valid Short rendered'
            raise RuntimeError(f'Short failed deterministic technical checks: {reasons}')

        chosen = max(tech_candidates, key=lambda c: c['score'])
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
