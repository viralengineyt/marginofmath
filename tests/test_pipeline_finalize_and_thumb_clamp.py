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
