"""Generated content archive manager with automatic 3-day retention pruning."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
from shutil import copyfile, rmtree
from typing import Any

from engine.agents.strategy_store import atomic_write_text

DEFAULT_ARCHIVE_DIR = Path('archive')
DEFAULT_RETENTION_DAYS = 3
ARCHIVE_INDEX_FILENAME = 'index.json'


def _parse_iso_utc(raw: str | None) -> datetime | None:
    text = str(raw or '').strip()
    if not text:
        return None
    if text.endswith('Z'):
        text = text[:-1] + '+00:00'
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _slugify(value: str, fallback: str = 'video') -> str:
    cleaned = re.sub(r'[^a-z0-9]+', '-', (value or '').strip().lower()).strip('-')
    return cleaned[:48] or fallback


def _entry_timestamp(entry_dir: Path, meta: dict[str, Any] | None = None) -> datetime:
    if isinstance(meta, dict):
        for key in ('archived_at', 'created_at'):
            dt = _parse_iso_utc(meta.get(key))
            if dt is not None:
                return dt
    if entry_dir.exists():
        return datetime.fromtimestamp(entry_dir.stat().st_mtime, tz=timezone.utc)
    return datetime.now(timezone.utc)


def _load_index(index_path: Path) -> list[dict[str, Any]]:
    if not index_path.exists():
        return []
    try:
        data = json.loads(index_path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return []
    if isinstance(data, dict) and isinstance(data.get('entries'), list):
        return [row for row in data['entries'] if isinstance(row, dict)]
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    return []


def _write_index(archive_dir: Path, entries: list[dict[str, Any]], *, retention_days: int, now: datetime) -> None:
    archive_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        'retention_days': retention_days,
        'updated_at': now.isoformat(timespec='seconds'),
        'entries': entries,
    }
    atomic_write_text(archive_dir / ARCHIVE_INDEX_FILENAME, json.dumps(payload, indent=2) + '\n')


def prune_archive(
    archive_dir: Path = DEFAULT_ARCHIVE_DIR,
    *,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Remove archived content folders and index entries older than retention_days (default 3 days)."""
    archive_dir = Path(archive_dir)
    if retention_days < 0:
        raise ValueError(f'retention_days must be non-negative, got {retention_days}.')
    current_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    cutoff = current_now - timedelta(days=retention_days)

    entries = _load_index(archive_dir / ARCHIVE_INDEX_FILENAME)
    kept: list[dict[str, Any]] = []
    seen_paths: set[str] = set()

    for row in entries:
        rel_dir = str(row.get('archive_rel_dir') or '').strip()
        if not rel_dir:
            continue
        entry_dir = archive_dir / rel_dir
        created_dt = _parse_iso_utc(row.get('archived_at') or row.get('created_at'))
        if created_dt is None and entry_dir.exists():
            created_dt = _entry_timestamp(entry_dir)
        if created_dt is None or created_dt < cutoff:
            if entry_dir.exists():
                rmtree(entry_dir, ignore_errors=True)
            continue
        seen_paths.add(rel_dir.replace('\\', '/'))
        kept.append(row)

    # Also prune any untracked dated/item folders inside archive/ older than cutoff, and drop empty date folders.
    if archive_dir.exists():
        for date_dir in list(archive_dir.iterdir()):
            if not date_dir.is_dir():
                continue
            for item_dir in list(date_dir.iterdir()):
                if not item_dir.is_dir():
                    continue
                rel = f'{date_dir.name}/{item_dir.name}'
                if rel in seen_paths:
                    continue
                meta_file = item_dir / 'metadata.json'
                meta: dict[str, Any] = {}
                if meta_file.exists():
                    try:
                        loaded = json.loads(meta_file.read_text(encoding='utf-8'))
                        if isinstance(loaded, dict):
                            meta = loaded
                    except (OSError, json.JSONDecodeError):
                        meta = {}
                ts = _entry_timestamp(item_dir, meta)
                if ts < cutoff:
                    rmtree(item_dir, ignore_errors=True)
            try:
                if not any(date_dir.iterdir()):
                    date_dir.rmdir()
            except OSError:
                pass

    _write_index(archive_dir, kept, retention_days=retention_days, now=current_now)
    return kept


def archive_bundle(
    bundle_dir: Path,
    *,
    archive_dir: Path = DEFAULT_ARCHIVE_DIR,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    publish_results: dict[str, dict[str, Any]] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Save a generated video bundle into archive/YYYY-MM-DD/<entry>/ and prune entries > retention_days."""
    bundle_dir = Path(bundle_dir)
    archive_dir = Path(archive_dir)
    meta_path = bundle_dir / 'metadata.json'
    if not meta_path.exists():
        raise FileNotFoundError(f'Bundle metadata not found: {meta_path}')

    metadata = json.loads(meta_path.read_text(encoding='utf-8'))
    if metadata.get('skipped_reason'):
        kept = prune_archive(archive_dir, retention_days=retention_days, now=now)
        return {'archived': False, 'reason': str(metadata['skipped_reason']), 'active_count': len(kept)}

    current_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    kept = prune_archive(archive_dir, retention_days=retention_days, now=current_now)

    created_raw = str(metadata.get('created_at') or '').strip()
    created_dt = _parse_iso_utc(created_raw) or current_now
    date_folder = created_dt.strftime('%Y-%m-%d')
    time_part = created_dt.strftime('%H%M%S')

    content_mode = str(metadata.get('content_mode') or 'short')
    topic = metadata.get('topic') if isinstance(metadata.get('topic'), dict) else {}
    script = metadata.get('script') if isinstance(metadata.get('script'), dict) else {}
    topic_id = str(topic.get('id') or script.get('topic_id') or '').strip()
    title = str(script.get('title') or '').strip()
    slug = _slugify(topic_id or title, fallback=content_mode)

    # Deduplicate updates for the same bundle (e.g. generate followed by finalize).
    existing = next(
        (
            row for row in kept
            if (created_raw and row.get('created_at') == created_raw and row.get('content_mode') == content_mode and row.get('topic_id') == topic_id)
        ),
        None,
    )

    if existing is not None:
        rel_dir = str(existing['archive_rel_dir'])
        entry_dir = archive_dir / rel_dir
    else:
        base_name = f'{content_mode}-{time_part}-{slug}'
        rel_dir = f'{date_folder}/{base_name}'
        entry_dir = archive_dir / rel_dir
        suffix = 2
        while entry_dir.exists():
            rel_dir = f'{date_folder}/{base_name}-{suffix}'
            entry_dir = archive_dir / rel_dir
            suffix += 1

    entry_dir.mkdir(parents=True, exist_ok=True)

    video_name = str(metadata.get('video_file') or 'video.mp4')
    src_video = bundle_dir / video_name
    if src_video.exists() and src_video.is_file():
        copyfile(src_video, entry_dir / video_name)

    thumb_name = str(metadata.get('thumbnail_file') or '').strip()
    if thumb_name:
        src_thumb = bundle_dir / thumb_name
        if src_thumb.exists() and src_thumb.is_file():
            copyfile(src_thumb, entry_dir / thumb_name)

    archived_meta = dict(metadata)
    archived_meta['retention_days'] = retention_days
    archived_meta['archived_at'] = current_now.isoformat(timespec='seconds')
    archived_meta['expires_at'] = (created_dt + timedelta(days=retention_days)).isoformat(timespec='seconds')
    if publish_results:
        archived_meta['publish_results'] = publish_results
    atomic_write_text(entry_dir / 'metadata.json', json.dumps(archived_meta, indent=2) + '\n')

    if publish_results:
        atomic_write_text(entry_dir / 'publish_results.json', json.dumps(publish_results, indent=2) + '\n')

    platforms_published: dict[str, Any] = dict((existing or {}).get('platforms') or {})
    if isinstance(publish_results, dict):
        for plat, res in publish_results.items():
            if isinstance(res, dict) and res.get('status') == 'published':
                info: dict[str, Any] = {'status': 'published'}
                for key in ('video_id', 'url', 'media_id', 'permalink', 'publish_at'):
                    if res.get(key):
                        info[key] = res[key]
                platforms_published[plat] = info

    index_record: dict[str, Any] = {
        'id': Path(rel_dir).name,
        'archive_rel_dir': rel_dir.replace('\\', '/'),
        'content_mode': content_mode,
        'video_format': str(metadata.get('video_format') or ('long' if content_mode == 'longform' else 'short')),
        'sample': bool(metadata.get('sample')),
        'topic_id': topic_id,
        'title': title,
        'created_at': created_raw or created_dt.isoformat(timespec='seconds'),
        'archived_at': archived_meta['archived_at'],
        'expires_at': archived_meta['expires_at'],
        'retention_days': retention_days,
        'platforms': platforms_published,
    }

    if existing is not None:
        idx = kept.index(existing)
        kept[idx] = index_record
    else:
        kept.append(index_record)

    _write_index(archive_dir, kept, retention_days=retention_days, now=current_now)
    return {
        'archived': True,
        'entry_dir': str(entry_dir),
        'archive_rel_dir': rel_dir.replace('\\', '/'),
        'expires_at': archived_meta['expires_at'],
        'active_count': len(kept),
    }
