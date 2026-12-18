from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

from engine import pipeline
from engine.renderer.thumbnail import clamp_thumbnail_text


def test_pipeline_cli_finalize_succeeds_without_attribute_error(tmp_path: Path, monkeypatch):
    bundle_dir = tmp_path / 'bundle'
    results_dir = tmp_path / 'results'
    bundle_dir.mkdir(parents=True, exist_ok=True)
    results_dir.mkdir(parents=True, exist_ok=True)
    (bundle_dir / 'metadata.json').write_text(
        json.dumps({'version': 1, 'sample': True, 'video_file': 'video.mp4'}),
        encoding='utf-8',
    )

    monkeypatch.setattr(
        sys,
        'argv',
        ['engine.pipeline', 'finalize', '--bundle-dir', str(bundle_dir), '--results-dir', str(results_dir)],
    )
    with patch('engine.pipeline.finalize_bundle_state', return_value={'recorded': False, 'reason': 'sample_or_skipped'}) as mock_fin:
        pipeline.main()
    assert mock_fin.call_count == 1


def test_clamp_thumbnail_text_enforces_max_3_words_and_strips_connectors():
    assert clamp_thumbnail_text('$4K LOAN vs BUFFER', max_words=3) == '$4K LOAN'
    assert clamp_thumbnail_text('Why Free Shipping Costs You $320', max_words=3) == 'Why Free Shipping'
    assert clamp_thumbnail_text('MONEY MATH', title='MONEY MATH', max_words=3) != 'MONEY MATH'


def test_post_top_level_comment_waits_retries_and_verifies():
    from engine.agents.uploader_agent import _post_top_level_comment

    sleeps: list[float] = []
    insert_calls = 0

    class _InsertExec:
        def __init__(self, fail: bool):
            self._fail = fail

        def execute(self):
            if self._fail:
                raise RuntimeError('HTTP 404 video not indexed yet')
            return {'id': 'cmt_verified_123'}

    class _ListExec:
        def execute(self):
            return {'items': [{'id': 'cmt_verified_123'}]}

    class _CommentThreads:
        def insert(self, **kwargs):
            nonlocal insert_calls
            insert_calls += 1
            return _InsertExec(fail=(insert_calls == 1))

        def list(self, **kwargs):
            return _ListExec()

    class _FakeYT:
        def commentThreads(self):
            return _CommentThreads()

    cid, posted = _post_top_level_comment(
        _FakeYT(),
        'vid_abc',
        'Test pinned math challenge?',
        index_wait_sec=10.0,
        retry_backoff_sec=5.0,
        max_retries=2,
        sleep_fn=sleeps.append,
    )
    assert posted is True
    assert cid == 'cmt_verified_123'
    assert sleeps == [10.0, 5.0]
    assert insert_calls == 2


def test_publish_youtube_posts_comment_for_both_short_and_long(tmp_path: Path):
    from unittest.mock import MagicMock

    for fmt in ('short', 'long'):
        bdir = tmp_path / f'bundle_{fmt}'
        bdir.mkdir(parents=True, exist_ok=True)
        video_path = bdir / 'video.mp4'
        video_path.write_bytes(b'fake-mp4')
        script_obj = {
            'video_format': fmt,
            'title': 'Test Video Title',
            'pinned_math_challenge': f'Challenge for {fmt}?',
            'beats': [{'narration': 'Test narration $100.', 'duration': 5.0}],
        }
        (bdir / 'script.json').write_text(json.dumps(script_obj), encoding='utf-8')
        (bdir / 'metadata.json').write_text(
            json.dumps({
                'video_format': fmt,
                'video': 'video.mp4',
                'script': script_obj,
            }),
            encoding='utf-8',
        )
        res_path = tmp_path / f'youtube_{fmt}.json'

        fake_yt_res = {
            'video_id': f'vid_{fmt}',
            'url': f'https://youtu.be/vid_{fmt}',
            'comment_id': f'cmt_{fmt}',
            'comment_posted': True,
        }
        with patch('engine.agents.uploader_agent.upload_video', return_value=fake_yt_res) as mock_up:
            out = pipeline.publish_bundle_platform(
                bdir,
                'youtube',
                result_path=res_path,
                theme_cfg={'brand': {'name': 'Margin of Math'}, 'publishing': {'disclaimer': 'Educational math.', 'youtube': {}}},
            )
            mock_up.assert_called_once()
        assert out['comment_id'] == f'cmt_{fmt}'
        assert out['comment_posted'] is True
        saved = json.loads(res_path.read_text(encoding='utf-8'))
        assert saved['comment_id'] == f'cmt_{fmt}'
        assert saved['comment_posted'] is True


def test_short_description_no_full_full_and_names_non_matching_companion_as_latest():
    from engine.agents.uploader_agent import _build_reach_metadata

    script = {
        'video_format': 'short',
        'title': 'Free Shipping Trap',
        'topic': 'shipping threshold',
        'beats': [{'narration': 'Do not add $14 just to save $6.'}],
    }
    theme_cfg = {'brand': {'name': 'Margin of Math'}, 'publishing': {'disclaimer': 'Educational math.', 'youtube': {}}}
    _, desc, _ = _build_reach_metadata(
        script,
        theme_cfg,
        video_format='short',
        companion_explainer={
            'video_id': 'xyz123',
            'title': 'Unrelated Retirement Math',
            'duration_label': 'full',
            'match_reason': 'latest_8_9m_fallback',
        },
    )
    assert 'Full full' not in desc
    assert 'full full' not in desc.lower()
    # An unrelated long video is still named, but only as the latest one, never as this Short's breakdown.
    assert 'Latest long video on our channel: "Unrelated Retirement Math"' in desc
    assert 'breakdown on our channel: "Unrelated' not in desc

    _, desc_matched, _ = _build_reach_metadata(
        script,
        theme_cfg,
        video_format='short',
        companion_explainer={
            'video_id': 'match999',
            'title': 'Shipping Math Deep Dive',
            'duration_label': 'full',
            'match_reason': 'topic_overlap',
        },
    )
    assert 'Full full' not in desc_matched
    assert 'full full' not in desc_matched.lower()
    assert 'Shipping Math Deep Dive' in desc_matched

