from argparse import ArgumentParser
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import yaml

from engine.agents.director_gate import evaluate_director_gate
from engine.agents.editor_agent import render_short
from engine.agents.qa_agent import inspect_video
from engine.agents.video_qa_gate import run_mp4_qa_gate

SAMPLE_SCRIPT = {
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


def render_sample_preview(theme_cfg: dict, preview_path: Path) -> None:
    """Render a zero-API-cost local Short preview without touching YouTube or memory."""
    sample = dict(SAMPLE_SCRIPT)
    preview_path.parent.mkdir(parents=True, exist_ok=True)
    tele_out = preview_path.with_name(f'{preview_path.stem}-telemetry.json')
    filmstrip_out = preview_path.parent / 'qa_filmstrip.png'
    with TemporaryDirectory(prefix='marginofmath-sample-') as temp:
        video_path = render_short(theme_cfg, sample, Path(temp), telemetry_path=tele_out)
        gate = evaluate_director_gate(
            theme_cfg, sample, video_path=video_path, check_media=True, ignore_fingerprint_history=True,
        )
        if not gate.passed:
            raise RuntimeError(f'Sample preview failed Director gate ({gate.failing_stage}): {"; ".join(gate.reasons)}')
        ok, reason = inspect_video(video_path, theme_cfg)
        if not ok:
            raise RuntimeError(f'Sample preview failed QA: {reason}')
        copyfile(video_path, preview_path)
    qa_res = run_mp4_qa_gate(
        preview_path,
        telemetry_path=tele_out,
        content_mode='short',
        filmstrip_path=filmstrip_out,
    )
    if not qa_res.passed:
        raise RuntimeError('Sample Short preview failed MP4 QA Gate: ' + '; '.join(qa_res.reasons))
    print(f'Sample preview rendered: {preview_path} (QA passed, filmstrip={filmstrip_out})')


def main() -> None:
    parser = ArgumentParser(description='Render and optionally upload a Margin of Math Short or long-form preview.')
    parser.add_argument('--preview', type=Path, metavar='MP4', help='Save the verified render locally for review.')
    parser.add_argument('--sample', action='store_true', help='Render a zero-API-cost local sample preview.')
    parser.add_argument('--longform', action='store_true',
                        help='Run 16:9 landscape long-form generation instead of a 9:16 Short.')
    parser.add_argument('--platforms', choices=['both', 'youtube', 'instagram', 'none'], default=None,
                        help='Target publishing platforms (both, youtube, instagram, none).')
    parser.add_argument('--bundle-dir', type=Path, default=None,
                        help='Directory to write/read generated video bundle (video.mp4 + metadata.json).')
    parser.add_argument('--generate-only', action='store_true',
                        help='Generate verified bundle into --bundle-dir without uploading.')
    parser.add_argument('--publish-only', action='store_true',
                        help='Publish an existing --bundle-dir without regenerating the video.')
    parser.add_argument('--slot', choices=['auto', 'midweek', 'bonus', 'weekend'], default='auto',
                        help='Weekly release slot when --longform is set.')
    parser.add_argument('--tier', choices=['auto', 'standard_4_5m', 'extended_7_9m', 'pilot_8_9m'], default='auto',
                        help='Long-form duration tier when --longform is set.')
    parser.add_argument('--thumbnail', type=Path, default=None,
                        help='Optional 1280x720 thumbnail PNG output path when --longform is set.')
    parser.add_argument('--thumb-archetype',
                        choices=['auto', 'split_contrast', 'bold_number_prop', 'triptych_arc', 'diegetic_meter'],
                        default='auto',
                        help='Optional 1280x720 thumbnail archetype override when --longform is set.')
    parser.add_argument('--palette', choices=['warm_ivory', 'cobalt_ivory'], default=None,
                        help='Override palette variant (warm_ivory or cobalt_ivory).')
    parser.add_argument('--fps', type=int, default=None,
                        help='Override target render frame rate (default: 60).')
    args = parser.parse_args()
    active_cfg = yaml.safe_load(Path('config/active_theme.yaml').read_text(encoding='utf-8'))
    theme_name = active_cfg['active_theme']
    theme_cfg = yaml.safe_load(
        Path(f'config/themes/{theme_name}/theme.yaml').read_text(encoding='utf-8')
    )
    if args.palette:
        theme_cfg.setdefault('visuals', {})['palette_variant'] = args.palette
    if args.fps is not None:
        theme_cfg.setdefault('visuals', {})['fps'] = int(args.fps)

    if args.publish_only:
        from engine.pipeline import finalize_bundle_state, publish_bundle_parallel

        target_bundle = args.bundle_dir or Path('tmp/bundle')
        target_platforms = args.platforms or 'both'
        results = publish_bundle_parallel(
            target_bundle,
            platforms=target_platforms,
            results_dir=target_bundle / 'results',
            theme_cfg=theme_cfg,
        )
        finalize_bundle_state(target_bundle, results, archive_dir=Path('archive'))
        return

    if args.longform:
        if args.platforms is not None or args.generate_only or args.bundle_dir is not None:
            from engine.pipeline import finalize_bundle_state, generate_bundle, publish_bundle_parallel

            target_bundle = args.bundle_dir or Path('tmp/longform-bundle')
            effective_platforms = 'none' if (args.sample or args.generate_only or args.preview is not None) else (args.platforms or 'youtube')
            generate_bundle(
                content_mode='longform',
                bundle_dir=target_bundle,
                tier=args.tier,
                slot=args.slot,
                palette=args.palette,
                thumb_archetype=args.thumb_archetype,
                sample=args.sample,
                persist_learning=(effective_platforms != 'none'),
                preview_copy_path=args.preview,
                archive_dir=Path('archive'),
            )
            if effective_platforms != 'none':
                results = publish_bundle_parallel(
                    target_bundle,
                    platforms=effective_platforms,
                    results_dir=target_bundle / 'results',
                    theme_cfg=theme_cfg,
                )
                finalize_bundle_state(target_bundle, results, archive_dir=Path('archive'))
            return

        from engine.weekly_episode import main as weekly_main, render_sample_longform_preview

        out_mp4 = args.preview or Path('tmp/weekly-episode-sample.mp4')
        arch_override = None if args.thumb_archetype == 'auto' else args.thumb_archetype
        if args.sample:
            info = render_sample_longform_preview(
                theme_cfg, out_mp4, tier=args.tier, thumbnail_path=args.thumbnail, thumb_archetype=arch_override,
            )
            qa_res = run_mp4_qa_gate(
                Path(info['video_path']),
                telemetry_path=Path(info['telemetry_path']) if info.get('telemetry_path') else None,
                content_mode='longform',
                thumb_path=Path(info['thumbnail_path']) if info.get('thumbnail_path') else None,
                filmstrip_path=out_mp4.with_name(f'{out_mp4.stem}-filmstrip.png'),
            )
            if not qa_res.passed:
                raise SystemExit('Sample long-form failed MP4 QA Gate: ' + '; '.join(qa_res.reasons))
            return
        import sys
        argv = ['engine.weekly_episode', '--preview', str(out_mp4)]
        if args.tier:
            argv.extend(['--tier', args.tier])
        if args.palette:
            argv.extend(['--palette', args.palette])
        if args.thumbnail:
            argv.extend(['--thumbnail', str(args.thumbnail)])
        if args.thumb_archetype:
            argv.extend(['--thumb-archetype', args.thumb_archetype])
        old_argv = sys.argv
        try:
            sys.argv = argv
            weekly_main()
        finally:
            sys.argv = old_argv
        return
    if args.sample:
        render_sample_preview(theme_cfg, args.preview or Path('tmp/margin-of-math-preview.mp4'))
        return
    from engine.orchestrator import run_pipeline
    models_cfg = yaml.safe_load(Path('config/models.yaml').read_text(encoding='utf-8'))
    run_pipeline(
        theme_cfg=theme_cfg,
        models_cfg=models_cfg,
        preview_path=args.preview,
        platforms=args.platforms or 'both',
        bundle_dir=args.bundle_dir,
        generate_only=args.generate_only,
        archive_dir=Path('archive'),
    )


if __name__ == '__main__':
    main()
