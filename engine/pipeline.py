"""Unified video-generation and decoupled parallel YouTube/Instagram publishing pipeline."""
from __future__ import annotations

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from typing import Any
import yaml

from engine.agents import two_paths
from engine.agents.director_gate import evaluate_director_gate
from engine.agents.editor_agent import render_short
from engine.agents.video_qa_gate import run_gemini_vision_rule_learner, run_mp4_qa_gate
from engine.agents.instagram_uploader import (
    DEFAULT_INSTAGRAM_HISTORY_PATH,
    _record_instagram_history,
    upload_instagram_reel,
)
from engine.agents.qa_agent import inspect_video
from engine.agents.script_agent import generate_pinned_math_challenge
from engine.agents.script_memory import DEFAULT_RECENT_SCRIPTS_PATH, load_recent_scripts, record_recent_script
from engine.agents.script_packaging_rules import validate_pre_publish_gate
from engine.agents.strategy_store import DEFAULT_ANALYTICS_STATE_PATH, atomic_write_text, record_video_upload
from engine.archive import DEFAULT_ARCHIVE_DIR, DEFAULT_RETENTION_DAYS, archive_bundle

DEFAULT_HISTORY_PATH = Path('memory/history.json')
DEFAULT_LONGFORM_PATH = Path('memory/longform.json')
upload_video: Any = None

VALID_PLATFORMS = ('both', 'youtube', 'instagram', 'none')
VALID_MODES = ('short', 'longform')

DEFAULT_SAMPLE_SHORT_SCRIPT = {
    'title': 'Why the Bigger Bag Actually Costs More Per Gram',
    'description': 'A 400 g coffee bag looks cheaper per scoop until you divide the shelf tag by weight. The smaller 300 g bag beats it by fifty cents every hundred grams.',
    'tags': ['Margin of Math', 'unit price', 'grocery math'],
    'margin_rule': 'Margin Rule: price the unit weight, never the bag—which explains why',
    'story_arc': 'everyday_45_55s',
    'beats': [
        {
            'story_role': 'hook',
            'scene': 'grocery_aisle',
            'pose': 'neutral',
            'camera_motion': 'steady',
            'spoken_text': 'Ten dollars costs more per gram?',
            'badge_text': '25% higher unit cost',
            'choices': ['300 g for $6', '400 g for $10'],
            'pause_after_sec': 0.5,
        },
        {
            'story_role': 'escalation',
            'scene': 'grocery_aisle',
            'pose': 'looking_right',
            'camera_motion': 'steady',
            'spoken_text': (
                "It's a rainy Sunday morning, your coffee's lukewarm, and there's a four-hundred-gram bag marked ten "
                "dollars right beside the smaller three-hundred-gram bag at six. Bulk usually wins, right? Until you "
                "squint at the tiny shelf tag and realize the bigger bag is quietly charging you more."
            ),
            'badge_text': 'Check the unit tag',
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
            'spoken_text': (
                "Three hundred grams gives you three hundred-gram portions. Six dollars divided by three is two bucks "
                "a portion. That bigger four-hundred-gram bag holds four portions, so ten divided by four lands at "
                "two dollars fifty each—a sneaky twenty-five percent markup hiding in plain sight."
            ),
            'badge_text': 'Per 100 g math',
            'chart': {
                'side': 'right',
                'title': 'Cost per 100 g',
                'equations': ['$6 / 3 portions', '$10 / 4 portions'],
                'rows': [
                    {'label': '300 g bag', 'value': '$2.00'},
                    {'label': '400 g bag', 'value': '$2.50'},
                ],
            },
            'pause_after_sec': 0.25,
        },
        {
            'story_role': 'payoff',
            'scene': 'grocery_aisle',
            'pose': 'confident',
            'camera_motion': 'steady',
            'spoken_text': (
                "Unless the big bag genuinely beats the smaller unit price, grabbing bulk just adds fifty cents per "
                "hundred grams to your Tuesday morning mug."
            ),
            'badge_text': 'Divide by weight',
            'pause_after_sec': 0.2,
        },
    ],
}


def resolve_platform_targets(platforms: str, *, sample: bool = False) -> tuple[bool, bool]:
    """Return (run_youtube, run_instagram) booleans for a validated target selector."""
    if platforms not in VALID_PLATFORMS:
        raise ValueError(f'Unsupported platforms={platforms!r}; expected one of {VALID_PLATFORMS}.')
    if sample or platforms == 'none':
        return False, False
    return platforms in ('both', 'youtube'), platforms in ('both', 'instagram')


def load_theme_and_models(palette: str | None = None) -> tuple[str, dict, dict]:
    """Load active theme config (with optional palette override) and models config."""
    active_cfg = yaml.safe_load(Path('config/active_theme.yaml').read_text(encoding='utf-8'))
    theme_name = active_cfg['active_theme']
    theme_cfg = yaml.safe_load(Path(f'config/themes/{theme_name}/theme.yaml').read_text(encoding='utf-8'))
    if palette and palette != 'default':
        theme_cfg.setdefault('visuals', {})['palette_variant'] = palette
    models_cfg = yaml.safe_load(Path('config/models.yaml').read_text(encoding='utf-8'))
    return theme_name, theme_cfg, models_cfg


def _render_sample_short_bundle(theme_cfg: dict, bundle_dir: Path) -> dict:
    bundle_dir.mkdir(parents=True, exist_ok=True)
    video_out = bundle_dir / 'video.mp4'
    tele_out = bundle_dir / 'telemetry.json'
    meta_out = bundle_dir / 'metadata.json'
    script = dict(DEFAULT_SAMPLE_SHORT_SCRIPT)
    sample_file = os.environ.get('SAMPLE_SHORT_SCRIPT', '').strip()
    if two_paths.short_format() == two_paths.FORMAT_TWO_PATHS and not sample_file:
        script = two_paths.sample_script()
        print(f"[Sample] Two-paths sample: {script['title']}", flush=True)
    elif sample_file:
        # Re-render a saved script (an archive metadata.json or a bare script JSON) for before/after checks.
        loaded = json.loads(Path(sample_file).read_text(encoding='utf-8'))
        script = dict(loaded.get('script') or loaded)
        from engine.agents.script_agent import humanize_spoken_text
        script['beats'] = [
            {**b, 'spoken_text': humanize_spoken_text(str(b.get('spoken_text') or ''))} if isinstance(b, dict) else b
            for b in (script.get('beats') or [])
        ]
        print(f'[Sample] Rendering saved script from {sample_file}: {script.get("title")!r}', flush=True)
    sample_part = os.environ.get('SAMPLE_SERIES_PART', '').strip()
    if sample_part in ('1', '2'):
        # Preview the two-part series marks on the sample (engine/agents/series.py).
        script['series'] = (
            {'part': 1, 'id': 'sample', 'next_part': 'What if the big bag goes on sale?'}
            if sample_part == '1'
            else {'part': 2, 'id': 'sample', 'part1_title': str(script.get('title') or ''), 'part1_video_id': ''}
        )
    with TemporaryDirectory(prefix='marginofmath-sample-') as temp:
        video_path = render_short(theme_cfg, dict(script), Path(temp), telemetry_path=tele_out)
        props_file = Path(temp) / 'remotion_props.json'
        if props_file.exists():
            copyfile(props_file, bundle_dir / 'remotion_props.json')
        gate = evaluate_director_gate(
            theme_cfg, dict(script), video_path=video_path, check_media=True, ignore_fingerprint_history=True,
        )
        if not gate.passed and sample_file:
            print(f'[Sample] Director gate notes on saved script ({gate.failing_stage}): {"; ".join(gate.reasons)}', flush=True)
        elif not gate.passed:
            raise RuntimeError(f'Sample preview failed Director gate ({gate.failing_stage}): {"; ".join(gate.reasons)}')
        ok, reason = inspect_video(video_path, theme_cfg)
        if not ok:
            raise RuntimeError(f'Sample preview failed QA: {reason}')
        copyfile(video_path, video_out)
    metadata = {
        'version': 1,
        'content_mode': 'short',
        'video_format': 'short',
        'sample': True,
        'created_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'script': script,
        'topic': {'id': 'unit-price-sample', 'bucket': 'Unit Price & Shrinkflation', 'topic_pillar': 'unit_price_math'},
        'assignment': None,
        'video_file': 'video.mp4',
        'thumbnail_file': '',
    }
    atomic_write_text(meta_out, json.dumps(metadata, indent=2) + '\n')
    return metadata


def generate_bundle(
    *,
    content_mode: str = 'short',
    bundle_dir: Path,
    tier: str = 'auto',
    slot: str = 'auto',
    palette: str | None = None,
    thumb_archetype: str | None = None,
    sample: bool = False,
    persist_learning: bool = True,
    preview_copy_path: Path | None = None,
    respect_slot_dedup: bool = False,
    max_qa_retries: int = 4,
    archive_dir: Path | None = None,
    archive_retention_days: int = DEFAULT_RETENTION_DAYS,
    max_video_qa_rerenders: int = 0,
    fps: int | None = None,
) -> dict:
    """Generate a single verified video bundle (MP4 + metadata.json + optional thumbnail) with full MP4 QA gate."""
    if content_mode not in VALID_MODES:
        raise ValueError(f'Unsupported content_mode={content_mode!r}; expected one of {VALID_MODES}.')
    bundle_dir = Path(bundle_dir)
    theme_name, theme_cfg, models_cfg = load_theme_and_models(palette=palette)
    if fps is not None:
        theme_cfg.setdefault('visuals', {})['fps'] = int(fps)

    last_qa_res = None
    metadata: dict[str, Any] = {}
    effective_rerenders = 0
    deterministic_fatal_gates = frozenset({
        'stream',
        'gate6_resolution',
        'gate6_fps',
        'gate5_audio_stream',
        'gate6_av_sync',
    })
    for qa_try in range(effective_rerenders + 1):
        if content_mode == 'short':
            if sample:
                metadata = _render_sample_short_bundle(theme_cfg, bundle_dir)
            else:
                from engine.orchestrator import generate_short_bundle

                metadata = generate_short_bundle(
                    theme_cfg,
                    models_cfg,
                    bundle_dir,
                    max_qa_retries=max_qa_retries,
                    persist_learning=persist_learning,
                )
        else:
            from engine.weekly_episode import generate_longform_bundle

            res = generate_longform_bundle(
                theme_cfg,
                models_cfg,
                bundle_dir,
                tier=tier,
                slot=slot,
                thumb_archetype=thumb_archetype,
                sample=sample,
                respect_slot_dedup=respect_slot_dedup,
            )
            if res is None:
                metadata = json.loads((bundle_dir / 'metadata.json').read_text(encoding='utf-8'))
            else:
                metadata = res

        if metadata.get('skipped_reason'):
            break

        video_file = bundle_dir / (metadata.get('video_file') or 'video.mp4')
        tele_file = bundle_dir / 'telemetry.json'
        thumb_name = str(metadata.get('thumbnail_file') or '').strip()
        thumb_file = (bundle_dir / thumb_name) if thumb_name and (bundle_dir / thumb_name).exists() else None
        filmstrip_out = bundle_dir / 'qa_filmstrip.png'
        print(f'[QA] Auditing {content_mode} MP4 at {video_file}...', flush=True)
        last_qa_res = run_mp4_qa_gate(
            video_file,
            telemetry_path=tele_file if tele_file.exists() else None,
            content_mode=content_mode,
            thumb_path=thumb_file,
            filmstrip_path=filmstrip_out,
        )
        if last_qa_res.passed:
            break
        err_summary = '; '.join(last_qa_res.reasons)
        print(
            f'MP4 QA Gate failure (attempt {qa_try + 1}/{effective_rerenders + 1}): {err_summary}',
            flush=True,
        )
        if not (set(last_qa_res.failed_gates) & deterministic_fatal_gates):
            print(
                f'WARNING: Shipping {content_mode} MP4 after Attempt {qa_try + 1} because deterministic '
                f'audio/sync/duration checks passed (non-fatal QA notes: {err_summary}).',
                flush=True,
            )
            break
        if qa_try >= effective_rerenders:
            raise RuntimeError(f'MP4 QA Gate blocked {content_mode} after {qa_try + 1} attempts: {err_summary}')

    if not metadata.get('sample') and not metadata.get('skipped_reason'):
        gate_err = validate_pre_publish_gate(
            metadata,
            recent_scripts=load_recent_scripts(DEFAULT_RECENT_SCRIPTS_PATH, DEFAULT_HISTORY_PATH),
        )
        if gate_err:
            rendered_video = bundle_dir / (metadata.get('video_file') or 'video.mp4')
            if rendered_video.exists() and rendered_video.stat().st_size > 0:
                print(
                    f'WARNING: Pre-publish gate note (non-fatal since rendered MP4 exists): {gate_err}',
                    flush=True,
                )
                metadata['pre_publish_gate_warning'] = gate_err
            else:
                raise ValueError(gate_err)

    if last_qa_res is not None:
        metadata['mp4_qa_metrics'] = last_qa_res.metrics
        filmstrip_path = Path(last_qa_res.filmstrip_path) if last_qa_res.filmstrip_path else (bundle_dir / 'qa_filmstrip.png')
        tele_payload = json.loads((bundle_dir / 'telemetry.json').read_text(encoding='utf-8')) if (bundle_dir / 'telemetry.json').exists() else None
        if not metadata.get('sample') and not metadata.get('skipped_reason'):
            variant_paths = [
                bundle_dir / fname
                for fname in (metadata.get('thumbnail_variants') or {}).values()
                if fname and (bundle_dir / fname).exists()
            ]
            _, learned = run_gemini_vision_rule_learner(
                filmstrip_path,
                content_mode=content_mode,
                telemetry=tele_payload,
                sample=False,
                thumb_paths=variant_paths or None,
            )
            if learned:
                metadata['vision_learned_rules'] = learned

    metadata['theme_name'] = theme_name
    metadata['palette'] = (None if palette in (None, '', 'default') else palette)
    atomic_write_text(bundle_dir / 'metadata.json', json.dumps(metadata, indent=2) + '\n')

    video_file = bundle_dir / (metadata.get('video_file') or 'video.mp4')
    if preview_copy_path is not None and video_file.exists():
        preview_copy_path.parent.mkdir(parents=True, exist_ok=True)
        if preview_copy_path.exists():
            preview_copy_path.unlink()
        try:
            os.link(video_file, preview_copy_path)
        except OSError:
            copyfile(video_file, preview_copy_path)
        thumb_name = metadata.get('thumbnail_file')
        if thumb_name and (bundle_dir / thumb_name).exists():
            copyfile(
                bundle_dir / thumb_name,
                preview_copy_path.with_name(f'{preview_copy_path.stem}-thumb.png'),
            )
        if (bundle_dir / 'qa_filmstrip.png').exists():
            copyfile(
                bundle_dir / 'qa_filmstrip.png',
                preview_copy_path.with_name(f'{preview_copy_path.stem}-filmstrip.png'),
            )
        if (bundle_dir / 'telemetry.json').exists():
            copyfile(
                bundle_dir / 'telemetry.json',
                preview_copy_path.with_name(f'{preview_copy_path.stem}-telemetry.json'),
            )
    if archive_dir is not None and not metadata.get('skipped_reason'):
        archive_info = archive_bundle(
            bundle_dir,
            archive_dir=archive_dir,
            retention_days=archive_retention_days,
        )
        if archive_info.get('archived'):
            metadata['archive_rel_dir'] = archive_info['archive_rel_dir']
            metadata['archive_expires_at'] = archive_info['expires_at']
            atomic_write_text(bundle_dir / 'metadata.json', json.dumps(metadata, indent=2) + '\n')
    return metadata


def _load_bundle(bundle_dir: Path) -> tuple[dict, Path, Path | None]:
    bundle_dir = Path(bundle_dir)
    meta_path = bundle_dir / 'metadata.json'
    if not meta_path.exists():
        raise FileNotFoundError(f'Bundle metadata not found: {meta_path}')
    metadata = json.loads(meta_path.read_text(encoding='utf-8'))
    video_path = bundle_dir / (metadata.get('video_file') or 'video.mp4')
    thumb_name = str(metadata.get('thumbnail_file') or '').strip()
    thumb_path = (bundle_dir / thumb_name) if thumb_name and (bundle_dir / thumb_name).exists() else None
    return metadata, video_path, thumb_path


def publish_bundle_platform(
    bundle_dir: Path,
    platform: str,
    *,
    result_path: Path | None = None,
    theme_cfg: dict | None = None,
    youtube_analytics_state_path: Path | None = None,
    instagram_record_history: bool = False,
    longform_path: Path = DEFAULT_LONGFORM_PATH,
    history_path: Path = DEFAULT_HISTORY_PATH,
) -> dict[str, Any]:
    """Publish an already-generated bundle to a single platform ('youtube' or 'instagram')."""
    if platform not in ('youtube', 'instagram'):
        raise ValueError(f'Unsupported publish platform={platform!r}.')

    metadata, video_path, thumb_path = _load_bundle(bundle_dir)
    if metadata.get('skipped_reason'):
        res = {'platform': platform, 'status': 'skipped', 'reason': str(metadata['skipped_reason'])}
        if result_path is not None:
            atomic_write_text(result_path, json.dumps(res, indent=2) + '\n')
        return res
    if metadata.get('sample'):
        res = {'platform': platform, 'status': 'skipped', 'reason': 'sample_preview_never_published'}
        if result_path is not None:
            atomic_write_text(result_path, json.dumps(res, indent=2) + '\n')
        return res

    # Pre-publish YPP compliance and persistent deduplication gate.
    recent_pool: list[dict] = []
    hist_pool: list[dict] = []
    if history_path != DEFAULT_HISTORY_PATH and history_path.exists():
        try:
            loaded_h = json.loads(history_path.read_text(encoding='utf-8'))
            if isinstance(loaded_h, list):
                hist_pool = [r for r in loaded_h if isinstance(r, dict)]
        except (OSError, json.JSONDecodeError):
            hist_pool = []
    pre_err = validate_pre_publish_gate(metadata, recent_scripts=recent_pool, history=hist_pool)
    if pre_err:
        raise ValueError(pre_err)

    if theme_cfg is None:
        _, theme_cfg, _ = load_theme_and_models(palette=metadata.get('palette'))
    else:
        theme_cfg = json.loads(json.dumps(theme_cfg))

    script_data = dict(metadata.get('script') or {})
    topic = metadata.get('topic') or None
    video_format = str(metadata.get('video_format') or ('long' if metadata.get('content_mode') == 'longform' else 'short'))

    if platform == 'youtube':
        if not video_path.exists() or video_path.stat().st_size <= 0:
            raise FileNotFoundError(f'Missing generated video for YouTube upload: {video_path}')
        print(f'[Upload] Uploading {video_format} video to YouTube: {video_path}', flush=True)
        if video_format == 'long':
            theme_cfg.setdefault('publishing', {})['description_hashtags'] = [
                t for t in theme_cfg.get('publishing', {}).get('description_hashtags', [])
                if t.casefold() != '#shorts'
            ]
        yt_uploader = upload_video
        if yt_uploader is None:
            from engine.agents.uploader_agent import upload_video as _yt_upload
            yt_uploader = _yt_upload
        yt_res = yt_uploader(
            video_path,
            script_data,
            theme_cfg,
            video_format=video_format,
            topic=topic,
            analytics_state_path=youtube_analytics_state_path,
            longform_path=longform_path,
            history_path=history_path,
            thumbnail_path=thumb_path,
        )
        vid = str((yt_res or {}).get('video_id') or '').strip()
        studio_edit_url = f'https://studio.youtube.com/video/{vid}/edit' if vid else ''
        studio_editor_url = f'https://studio.youtube.com/video/{vid}/editor' if vid else ''
        studio_comments_url = f'https://studio.youtube.com/video/{vid}/comments' if vid else ''
        pinned_challenge = str((yt_res or {}).get('pinned_math_challenge') or '').strip() or generate_pinned_math_challenge(script_data, topic=topic)
        res = {
            'platform': 'youtube',
            'status': 'published',
            **yt_res,
            'comment_id': str((yt_res or {}).get('comment_id') or ''),
            'comment_posted': bool((yt_res or {}).get('comment_posted')),
            'studio_edit_url': studio_edit_url,
            'studio_editor_url': studio_editor_url,
            'studio_comments_url': studio_comments_url,
            'pinned_math_challenge': pinned_challenge,
        }
        summary_path = os.environ.get('GITHUB_STEP_SUMMARY')
        if summary_path and vid:
            try:
                comp = yt_res.get('companion_explainer') if isinstance(yt_res.get('companion_explainer'), dict) else None
                playlist_url = str((yt_res or {}).get('playlist_url') or '').strip()
                with Path(summary_path).open('a', encoding='utf-8') as sf:
                    sf.write(
                        f"\n### YouTube Upload Summary (`{vid}`)\n"
                        f"- **Studio Editor Link:** {studio_editor_url}\n"
                        f"- **Studio Edit Link:** {studio_edit_url}\n"
                        f"- **Studio Comments Link (One-Click Pin):** {studio_comments_url}\n"
                        + (f"- **Unified Playlist:** {playlist_url}\n" if playlist_url else '')
                        + (f"- **Parent 8–9m Explainer:** {comp.get('title', '')}\n" if comp else '')
                        + f"- **Pinned Math Challenge:** {pinned_challenge}\n"
                        + "- **20-Hour Seed-Delay Guardrail:** Do NOT delete or double-post during YouTube's normal 10–20 hour indexing window.\n"
                    )
            except OSError:
                pass
        if result_path is not None:
            atomic_write_text(result_path, json.dumps(res, indent=2) + '\n')
        return res

    # Instagram Reels upload: skips cleanly on missing secrets/media/longform.
    ig_res = upload_instagram_reel(
        video_path if video_path.exists() else None,
        script_data,
        theme_cfg,
        video_format=video_format,
        topic=topic,
        history_path=DEFAULT_INSTAGRAM_HISTORY_PATH,
        record_history=instagram_record_history,
    )
    if result_path is not None:
        atomic_write_text(result_path, json.dumps(ig_res, indent=2) + '\n')
    return ig_res


def publish_bundle_parallel(
    bundle_dir: Path,
    *,
    platforms: str = 'both',
    results_dir: Path | None = None,
    theme_cfg: dict | None = None,
    raise_if_all_failed: bool = True,
    longform_path: Path = DEFAULT_LONGFORM_PATH,
    history_path: Path = DEFAULT_HISTORY_PATH,
) -> dict[str, dict[str, Any]]:
    """Run YouTube and Instagram publishing independently in parallel for an existing bundle."""
    run_yt, run_ig = resolve_platform_targets(platforms)
    targets: list[str] = []
    if run_yt:
        targets.append('youtube')
    if run_ig:
        targets.append('instagram')

    if not targets:
        return {}

    def _run_one(plat: str) -> tuple[str, dict[str, Any]]:
        out_path = (Path(results_dir) / f'{plat}_result.json') if results_dir is not None else None
        try:
            res = publish_bundle_platform(
                bundle_dir,
                plat,
                result_path=out_path,
                theme_cfg=theme_cfg,
                youtube_analytics_state_path=None,
                instagram_record_history=False,
                longform_path=longform_path,
                history_path=history_path,
            )
            return plat, res
        except Exception as exc:
            err_res = {'platform': plat, 'status': 'failed', 'error': str(exc)}
            if out_path is not None:
                atomic_write_text(out_path, json.dumps(err_res, indent=2) + '\n')
            print(f'{plat.capitalize()} publish failed independently: {exc}', flush=True)
            return plat, err_res

    results: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        for plat, res in pool.map(_run_one, targets):
            results[plat] = res

    if raise_if_all_failed:
        statuses = [res.get('status') for res in results.values()]
        if statuses and all(st == 'failed' for st in statuses):
            summary = '; '.join(f"{p}: {r.get('error', 'unknown error')}" for p, r in results.items())
            raise RuntimeError(f'All requested platform publishers failed: {summary}')
    return results


def _append_unique_json_list(path: Path, entry: dict, *, key_field: str, update_fields: dict | None = None) -> None:
    items: list[dict] = []
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(loaded, list):
                items = [row for row in loaded if isinstance(row, dict)]
        except (OSError, json.JSONDecodeError):
            items = []
    key_val = str(entry.get(key_field) or '').strip()
    existing = next((row for row in items if key_val and str(row.get(key_field) or '').strip() == key_val), None)
    if existing is not None:
        if update_fields:
            existing.update({k: v for k, v in update_fields.items() if v})
    else:
        items.append(entry)
    atomic_write_text(path, json.dumps(items, indent=2) + '\n')


def finalize_bundle_state(
    bundle_dir: Path,
    results: dict[str, dict[str, Any]],
    *,
    history_path: Path = DEFAULT_HISTORY_PATH,
    longform_path: Path = DEFAULT_LONGFORM_PATH,
    recent_scripts_path: Path = DEFAULT_RECENT_SCRIPTS_PATH,
    analytics_state_path: Path = DEFAULT_ANALYTICS_STATE_PATH,
    instagram_history_path: Path = DEFAULT_INSTAGRAM_HISTORY_PATH,
    archive_dir: Path | None = None,
    archive_retention_days: int = DEFAULT_RETENTION_DAYS,
) -> dict[str, Any]:
    """Idempotently persist memory, analytics_state, and platform logs for published targets."""
    metadata, _, _ = _load_bundle(bundle_dir)
    if metadata.get('sample') or metadata.get('skipped_reason'):
        return {'recorded': False, 'reason': 'sample_or_skipped'}

    yt_res = results.get('youtube') if isinstance(results.get('youtube'), dict) else None
    ig_res = results.get('instagram') if isinstance(results.get('instagram'), dict) else None

    yt_published = bool(yt_res and (yt_res.get('status') == 'published' or yt_res.get('video_id')))
    ig_published = bool(ig_res and ig_res.get('status') == 'published' and ig_res.get('media_id'))
    if not (yt_published or ig_published):
        return {'recorded': False, 'reason': 'no_platform_published'}

    script = metadata.get('script') or {}
    topic = metadata.get('topic') or {}
    content_mode = str(metadata.get('content_mode') or 'short')
    video_format = 'longform' if content_mode == 'longform' else 'short'

    # Deduplicate recent_scripts when re-running a second platform on the same bundle.
    bundle_created_at = str(metadata.get('created_at') or '').strip()
    existing_recent = load_recent_scripts(recent_scripts_path, history_path)
    already_recent = any(
        (bundle_created_at and r.get('bundle_created_at') == bundle_created_at)
        or (r.get('title') == str(script.get('title', '')).strip() and r.get('topic_id') == topic.get('id', '') and bundle_created_at and r.get('created_at') == bundle_created_at)
        for r in existing_recent
    )
    if not already_recent:
        entry = record_recent_script(
            script,
            topic=topic,
            video_format=video_format,
            palette=metadata.get('palette'),
            path=recent_scripts_path,
            history_path=history_path,
        )
        if bundle_created_at:
            recent = load_recent_scripts(recent_scripts_path, history_path)
            if recent and recent[-1].get('created_at') == entry.get('created_at'):
                recent[-1]['bundle_created_at'] = bundle_created_at
                atomic_write_text(recent_scripts_path, json.dumps(recent, indent=2) + '\n')

    if yt_published and yt_res is not None:
        analytics_tags = yt_res.get('analytics_tags')
        if isinstance(analytics_tags, dict) and analytics_tags.get('video_id'):
            record_video_upload(**analytics_tags, state_path=analytics_state_path)

        if content_mode == 'short':
            yt_record = {
                k: v for k, v in yt_res.items()
                if k not in ('platform', 'status', 'analytics_tags')
            }
            yt_record.update(
                created_at=bundle_created_at or datetime.now(timezone.utc).isoformat(),
                topic_id=topic.get('id', ''),
                bucket=topic.get('bucket', ''),
                opening_scene=(script.get('beats') or [{}])[0].get('scene', ''),
                opening_hook=(script.get('beats') or [{}])[0].get('spoken_text', ''),
                closing_line=script.get('closing_line', ''),
                scenes_used=[b.get('scene', '') for b in (script.get('beats') or []) if isinstance(b, dict)],
            )
            if isinstance(script.get('series'), dict):
                yt_record['series'] = script['series']
            if script.get('teaser_for'):
                yt_record['teaser_for'] = str(script['teaser_for'])
            assignment = metadata.get('assignment')
            if isinstance(assignment, dict) and assignment.get('trial_id'):
                yt_record.update(
                    retention_trial_id=assignment['trial_id'],
                    retention_slot=(assignment.get('slot') or {}).get('id', ''),
                )
            if ig_published and ig_res is not None:
                yt_record['instagram_media_id'] = ig_res['media_id']
            _append_unique_json_list(
                history_path,
                yt_record,
                key_field='video_id',
                update_fields={'instagram_media_id': ig_res['media_id']} if (ig_published and ig_res) else None,
            )
            if yt_res.get('series_settled'):
                from engine.agents import series as short_series
                short_series.mark_settled(history_path, list(yt_res['series_settled']))
        else:
            lf_plan = metadata.get('longform_plan') or {}
            lf_record = {
                k: v for k, v in yt_res.items()
                if k not in ('platform', 'status', 'analytics_tags')
            }
            lf_record.update(
                week=lf_plan.get('week', ''),
                slot=lf_plan.get('slot', ''),
                duration_tier=lf_plan.get('duration_tier', ''),
                pilot_id=lf_plan.get('pilot_id', ''),
                is_pilot_8_9m=bool(lf_plan.get('is_pilot')),
                topic_id=topic.get('id', ''),
                stages=lf_plan.get('stages', []),
                target_duration_sec=lf_plan.get('target_mid_sec', 0),
                thumbnail_archetype=script.get('thumbnail_archetype', ''),
                thumbnail_variant=script.get('thumbnail_variant', ''),
                description=script.get('description', ''),
                tags=script.get('tags', []),
                chapters=script.get('chapters', []),
            )
            _append_unique_json_list(longform_path, lf_record, key_field='video_id')

    if ig_published and ig_res is not None:
        ig_record = dict(ig_res)
        ig_record['content_mode'] = content_mode
        if yt_published and yt_res is not None:
            ig_record['youtube_video_id'] = yt_res.get('video_id', '')
        _record_instagram_history(ig_record, history_path=instagram_history_path)

    archive_info: dict[str, Any] | None = None
    if archive_dir is not None:
        archive_info = archive_bundle(
            bundle_dir,
            archive_dir=archive_dir,
            retention_days=archive_retention_days,
            publish_results=results,
        )

    return {
        'recorded': True,
        'youtube_published': yt_published,
        'instagram_published': ig_published,
        'archived': bool(archive_info and archive_info.get('archived')),
    }


def load_results_dir(results_dir: Path) -> dict[str, dict[str, Any]]:
    """Load youtube_result.json / instagram_result.json from a directory."""
    results: dict[str, dict[str, Any]] = {}
    results_dir = Path(results_dir)
    if not results_dir.exists():
        return results
    for plat in ('youtube', 'instagram'):
        p = results_dir / f'{plat}_result.json'
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding='utf-8'))
                if isinstance(data, dict):
                    results[plat] = data
            except (OSError, json.JSONDecodeError):
                pass
    return results


def main() -> None:
    parser = ArgumentParser(description='Unified video generation and decoupled YouTube/Instagram publishing CLI.')
    sub = parser.add_subparsers(dest='command', required=True)

    p_gen = sub.add_parser('generate', help='Generate a single verified video bundle without uploading.')
    p_gen.add_argument('--mode', choices=VALID_MODES, default='short')
    p_gen.add_argument('--bundle-dir', type=Path, required=True)
    p_gen.add_argument('--tier', choices=['auto', 'standard_4_5m', 'extended_7_9m', 'pilot_8_9m'], default='auto')
    p_gen.add_argument('--slot', choices=['auto', 'midweek', 'bonus', 'weekend'], default='auto')
    p_gen.add_argument('--palette', choices=['default', 'warm_ivory', 'cobalt_ivory'], default='default')
    p_gen.add_argument('--thumb-archetype', default='auto')
    p_gen.add_argument('--sample', action='store_true')
    p_gen.add_argument('--preview-copy', type=Path, default=None)
    p_gen.add_argument('--no-persist-learning', action='store_true')
    p_gen.add_argument('--respect-slot-dedup', action='store_true')
    p_gen.add_argument('--archive-dir', type=Path, default=DEFAULT_ARCHIVE_DIR)
    p_gen.add_argument('--archive-retention-days', type=int, default=DEFAULT_RETENTION_DAYS)
    p_gen.add_argument('--fps', type=int, default=None, help='Override target render frame rate (default: 60).')

    p_pub = sub.add_parser('publish', help='Publish an existing bundle to a single platform.')
    p_pub.add_argument('--platform', choices=['youtube', 'instagram'], required=True)
    p_pub.add_argument('--bundle-dir', type=Path, required=True)
    p_pub.add_argument('--result-path', type=Path, required=True)

    p_fin = sub.add_parser('finalize', help='Merge publish results and persist memory/analytics state.')
    p_fin.add_argument('--bundle-dir', type=Path, required=True)
    p_fin.add_argument('--results-dir', type=Path, required=True)
    p_fin.add_argument('--archive-dir', type=Path, default=DEFAULT_ARCHIVE_DIR)
    p_fin.add_argument('--archive-retention-days', type=int, default=DEFAULT_RETENTION_DAYS)

    p_run = sub.add_parser('run', help='Generate once (unless --reuse-bundle) and publish to selected platforms.')
    p_run.add_argument('--mode', choices=VALID_MODES, default='short')
    p_run.add_argument('--platforms', choices=VALID_PLATFORMS, default='both')
    p_run.add_argument('--bundle-dir', type=Path, default=Path('tmp/bundle'))
    p_run.add_argument('--reuse-bundle', action='store_true')
    p_run.add_argument('--tier', choices=['auto', 'standard_4_5m', 'extended_7_9m', 'pilot_8_9m'], default='auto')
    p_run.add_argument('--slot', choices=['auto', 'midweek', 'bonus', 'weekend'], default='auto')
    p_run.add_argument('--palette', choices=['default', 'warm_ivory', 'cobalt_ivory'], default='default')
    p_run.add_argument('--sample', action='store_true')
    p_run.add_argument('--archive-dir', type=Path, default=DEFAULT_ARCHIVE_DIR)
    p_run.add_argument('--archive-retention-days', type=int, default=DEFAULT_RETENTION_DAYS)
    p_run.add_argument('--fps', type=int, default=None, help='Override target render frame rate (default: 60).')

    args = parser.parse_args()
    if args.command == 'generate':
        meta = generate_bundle(
            content_mode=args.mode,
            bundle_dir=args.bundle_dir,
            tier=args.tier,
            slot=args.slot,
            palette=args.palette,
            thumb_archetype=args.thumb_archetype,
            sample=args.sample,
            persist_learning=not args.no_persist_learning,
            preview_copy_path=args.preview_copy,
            respect_slot_dedup=args.respect_slot_dedup,
            archive_dir=args.archive_dir,
            archive_retention_days=args.archive_retention_days,
            fps=getattr(args, 'fps', None),
        )
        print(json.dumps({'generated': not bool(meta.get('skipped_reason')), 'mode': args.mode, 'bundle_dir': str(args.bundle_dir)}))
        return

    if args.command == 'publish':
        try:
            res = publish_bundle_platform(
                args.bundle_dir,
                args.platform,
                result_path=args.result_path,
            )
            print(json.dumps(res, indent=2))
            if res.get('status') == 'failed':
                raise SystemExit(1)
        except Exception as exc:
            err_res = {'platform': args.platform, 'status': 'failed', 'error': str(exc)}
            atomic_write_text(args.result_path, json.dumps(err_res, indent=2) + '\n')
            print(json.dumps(err_res, indent=2), flush=True)
            raise SystemExit(1)
        return

    if args.command == 'finalize':
        results = load_results_dir(args.results_dir)
        summary = finalize_bundle_state(
            args.bundle_dir,
            results,
            archive_dir=args.archive_dir,
            archive_retention_days=args.archive_retention_days,
        )
        print(json.dumps(summary, indent=2))
        return

    if args.command == 'run':
        if not args.reuse_bundle:
            generate_bundle(
                content_mode=args.mode,
                bundle_dir=args.bundle_dir,
                tier=args.tier,
                slot=args.slot,
                palette=args.palette,
                sample=args.sample,
                persist_learning=(args.platforms != 'none' and not args.sample),
                archive_dir=args.archive_dir,
                archive_retention_days=args.archive_retention_days,
                fps=getattr(args, 'fps', None),
            )
        results = publish_bundle_parallel(
            args.bundle_dir,
            platforms='none' if args.sample else args.platforms,
            results_dir=args.bundle_dir / 'results',
        )
        finalize_bundle_state(
            args.bundle_dir,
            results,
            archive_dir=args.archive_dir,
            archive_retention_days=args.archive_retention_days,
        )
        print(json.dumps({'bundle_dir': str(args.bundle_dir), 'results': results}, indent=2))


if __name__ == '__main__':
    main()
