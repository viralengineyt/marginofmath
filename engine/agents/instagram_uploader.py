"""Instagram Reels publisher using Meta's Graph API (Unified Login)."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import zlib

from engine.agents.script_packaging_rules import (
    GENERAL_US_UK_HASHTAGS as _GENERAL_US_UK_HASHTAGS,
    PILLAR_HASHTAGS as _PILLAR_HASHTAGS,
    TAKEAWAY_TEMPLATES as _TAKEAWAY_TEMPLATES,
    clean_packaging_text as _clean_text,
    has_banned_meta_label,
    rotate_list as _rotate_list,
    strip_banned_meta_labels,
    strip_channel_suffix,
)
from engine.agents.strategy_store import (
    atomic_write_text,
    infer_topic_pillar,
    normalize_video_format,
)
from engine.renderer.design_tokens import probe_media

DEFAULT_INSTAGRAM_HISTORY_PATH = Path('memory/instagram.json')
DEFAULT_META_API_VERSION = 'v21.0'
DEFAULT_META_GRAPH_BASE = 'https://graph.facebook.com'
MAX_INSTAGRAM_CAPTION_CHARS = 2200
MAX_REELS_DURATION_SEC = 900.0
MIN_REELS_DURATION_SEC = 3.0

_YOUTUBE_WORDING_RE = re.compile(
    r'(?:'
    r'https?://(?:www\.)?(?:youtu\.be|youtube\.com)/\S+'
    r'|\byoutube(?:\s+studio|\s+shorts)?\b'
    r'|\brelated\s+video\b'
    r'|\bwatch\s+the\s+full\b[^.!?\n]*'
    r'|\bnext\s+watch\b[^.!?\n]*'
    r'|\bsee\s+the\s+complete\b[^.!?\n]*'
    r'|#shorts\b'
    r')',
    re.IGNORECASE,
)

_IG_BEGGING_OR_CTA_RE = re.compile(
    r'\b(?:'
    r'subscribe|hit\s+subscribe|like\s+and\s+subscribe|smash\s+(?:that\s+)?like|'
    r'ring\s+the\s+bell|turn\s+on\s+notifications|follow\s+for\s+more|'
    r'comment\s+below|tell\s+us\s+in\s+the\s+comments|let\s+me\s+know|'
    r'share\s+this\s+with\s+(?:a\s+friend|someone)|send\s+this\s+to\s+(?:a\s+friend|someone)|'
    r'tag\s+(?:a\s+friend|someone)|link\s+in\s+bio'
    r')\b',
    re.IGNORECASE,
)

_TRANSIENT_HTTP_STATUS = frozenset({408, 429, 500, 502, 503, 504})


class InstagramPublishError(RuntimeError):
    """Raised when Meta Graph API container creation, polling, or publishing fails."""


def sanitize_instagram_caption(text: str) -> str:
    """Remove YouTube-specific wording, #Shorts, verbal subscribe/follow begging, and meta-stamps."""
    cleaned = strip_banned_meta_labels(_clean_text(text))
    cleaned = _YOUTUBE_WORDING_RE.sub(' ', cleaned)
    cleaned = _IG_BEGGING_OR_CTA_RE.sub(' ', cleaned)
    cleaned = re.sub(r'[ \t]{2,}', ' ', cleaned)
    cleaned = re.sub(r'\s+([.,!?;:])', r'\1', cleaned)
    cleaned = re.sub(r'\n{3,}', '\n\n', cleaned)
    return cleaned.strip(' -—–\t\n')


def validate_instagram_caption(caption: str) -> str:
    """Return '' if caption satisfies Instagram editorial guardrails, else an error message."""
    text = (caption or '').strip()
    if not text:
        return 'Instagram caption must be non-empty.'
    if len(text) > MAX_INSTAGRAM_CAPTION_CHARS:
        return f'Instagram caption exceeds {MAX_INSTAGRAM_CAPTION_CHARS} characters.'
    if _YOUTUBE_WORDING_RE.search(text):
        return 'Instagram caption contains YouTube-specific wording, URL, or #Shorts tag.'
    if _IG_BEGGING_OR_CTA_RE.search(text):
        return 'Instagram caption contains verbal subscribe/follow begging or stacked CTAs.'
    if has_banned_meta_label(text):
        return 'Instagram caption contains banned meta-labels.'
    body_without_tags = re.sub(r'#\w+', '', text)
    if body_without_tags.count('?') > 1:
        return 'Instagram caption must not stack multiple CTA questions.'
    return ''


def build_instagram_caption(
    script_data: dict,
    theme_cfg: dict,
    *,
    topic: dict | None = None,
    history_path: Path | None = None,
) -> str:
    """Build a clean Instagram Reels caption without YouTube references or stacked CTAs."""
    cfg = theme_cfg.get('publishing') or {}
    title = sanitize_instagram_caption(strip_channel_suffix(str(script_data.get('title', ''))))
    summary = sanitize_instagram_caption(str(script_data.get('description', '')))
    takeaway = sanitize_instagram_caption(
        str(script_data.get('margin_rule') or script_data.get('closing_line') or '')
    )

    topic_id = str((topic or {}).get('id') or script_data.get('topic_id') or '').strip()
    bucket = str((topic or {}).get('bucket') or '').strip()
    pillar = str(
        (topic or {}).get('topic_pillar')
        or script_data.get('topic_pillar')
        or infer_topic_pillar(topic_id, bucket, title, summary)
    )

    history_count = 0
    if history_path and history_path.exists():
        try:
            hist = json.loads(history_path.read_text(encoding='utf-8'))
            if isinstance(hist, list):
                history_count = len(hist)
        except (OSError, json.JSONDecodeError):
            history_count = 0
    seed = zlib.crc32(f'{title}|{topic_id}|{pillar}|{history_count}'.encode('utf-8'))

    parts: list[str] = []
    if title and title.casefold() not in summary.casefold():
        parts.append(title)
    if summary:
        parts.append(summary)
    if takeaway and not takeaway.endswith('?') and takeaway.casefold() not in summary.casefold():
        if takeaway.casefold().startswith('margin rule'):
            parts.append(takeaway)
        else:
            tpl = _TAKEAWAY_TEMPLATES[seed % len(_TAKEAWAY_TEMPLATES)]
            parts.append(tpl.format(rule=takeaway))

    pillar_tags = _rotate_list(list(_PILLAR_HASHTAGS.get(pillar, _PILLAR_HASHTAGS['behavioral_trap'])), seed)
    general_tags = _rotate_list(list(_GENERAL_US_UK_HASHTAGS), seed // 5)
    candidates = ['#MarginOfMath', '#Reels', *pillar_tags[:2], *general_tags[:2]]
    hashtags: list[str] = []
    seen: set[str] = set()
    for tag in candidates:
        if tag.casefold() == '#shorts':
            continue
        key = tag.casefold()
        if key not in seen:
            seen.add(key)
            hashtags.append(tag)
        if len(hashtags) >= 5:
            break

    disclaimer = sanitize_instagram_caption(
        str(cfg.get('instagram_disclaimer') or cfg.get('disclaimer') or 'Educational content only — not financial advice.')
    )
    footer_parts = [p for p in (disclaimer, ' '.join(hashtags)) if p]
    footer = '\n\n'.join(footer_parts)

    body = '\n\n'.join(part for part in parts if part)
    budget = MAX_INSTAGRAM_CAPTION_CHARS - (len(footer) + (2 if body and footer else 0))
    if budget < 0:
        footer = ' '.join(hashtags)[:MAX_INSTAGRAM_CAPTION_CHARS]
        budget = MAX_INSTAGRAM_CAPTION_CHARS - (len(footer) + (2 if body and footer else 0))
    trimmed_body = body[:max(0, budget)].rstrip()
    caption = f'{trimmed_body}\n\n{footer}'.strip() if (trimmed_body and footer) else (trimmed_body or footer)
    err = validate_instagram_caption(caption)
    if err:
        raise InstagramPublishError(f'Invalid Instagram caption generated: {err}')
    return caption


def _resolve_graph_base(token: str) -> str:
    override = os.environ.get('META_GRAPH_API_BASE', '').strip().rstrip('/')
    version = os.environ.get('META_API_VERSION', DEFAULT_META_API_VERSION).strip().strip('/') or DEFAULT_META_API_VERSION
    if override:
        if override.endswith(f'/{version}') or re.search(r'/v\d+\.\d+$', override):
            return override
        return f'{override}/{version}'
    host = 'https://graph.instagram.com' if token.startswith(('IG', 'IGA')) else DEFAULT_META_GRAPH_BASE
    return f'{host}/{version}'


def _parse_meta_error(raw_body: bytes, status: int) -> str:
    text = raw_body.decode('utf-8', errors='replace')
    try:
        payload = json.loads(text)
        err = payload.get('error')
        if isinstance(err, dict):
            msg = err.get('message') or text
            code = err.get('code')
            subcode = err.get('error_subcode')
            return f'HTTP {status} (code={code}, subcode={subcode}): {msg}'
    except json.JSONDecodeError:
        pass
    return f'HTTP {status}: {text[:400]}'


def _redact_secrets(text: str) -> str:
    return re.sub(r'(access_token=)[^&\s\'"]+', r'\1[REDACTED]', text or '')


def _http_json(
    url: str,
    *,
    method: str = 'GET',
    form_data: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    raw_body: bytes | None = None,
    timeout_sec: float = 60.0,
    max_retries: int = 3,
    sleep_fn: Any = time.sleep,
) -> dict[str, Any]:
    req_headers = dict(headers or {})
    body_bytes = raw_body
    if form_data is not None:
        body_bytes = urlencode(form_data).encode('utf-8')
        req_headers.setdefault('Content-Type', 'application/x-www-form-urlencoded')

    last_exc: Exception | None = None
    for attempt in range(max_retries):
        req = Request(url, data=body_bytes, headers=req_headers, method=method)
        try:
            with urlopen(req, timeout=timeout_sec) as resp:
                raw = resp.read()
            return json.loads(raw.decode('utf-8')) if raw else {}
        except HTTPError as exc:
            err_body = exc.read() if hasattr(exc, 'read') else b''
            detail = _redact_secrets(_parse_meta_error(err_body, exc.code))
            last_exc = InstagramPublishError(detail)
            if exc.code in _TRANSIENT_HTTP_STATUS and attempt + 1 < max_retries:
                sleep_fn(1.5 * (attempt + 1))
                continue
            raise last_exc from exc
        except (URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_exc = InstagramPublishError(_redact_secrets(f'Meta Graph API request failed: {exc}'))
            if attempt + 1 < max_retries:
                sleep_fn(1.5 * (attempt + 1))
                continue
            raise last_exc from exc
    raise last_exc or InstagramPublishError('Meta Graph API request failed.')


def _check_reels_media_compatibility(
    video_path: Path | None,
    video_format: str,
    video_url: str | None,
) -> str | None:
    """Return a skip reason if media is missing/unready/incompatible for Reels, else None."""
    if video_format == 'long':
        return 'longform_not_reels_compatible'
    if video_url:
        return None
    if video_path is None or not video_path.exists() or not video_path.is_file():
        return 'missing_or_unready_media'
    if video_path.stat().st_size <= 0:
        return 'missing_or_unready_media'
    try:
        info = probe_media(video_path)
    except Exception:
        return None
    streams = info.get('streams') or []
    v_stream = next((s for s in streams if isinstance(s, dict) and s.get('codec_type') == 'video'), None)
    if v_stream:
        w = int(v_stream.get('width') or 0)
        h = int(v_stream.get('height') or 0)
        if w > 0 and h > 0 and w > h:
            return 'landscape_media_not_reels_compatible'
    dur = float((info.get('format') or {}).get('duration') or 0.0)
    if dur > MAX_REELS_DURATION_SEC or (0.0 < dur < MIN_REELS_DURATION_SEC):
        return f'duration_out_of_reels_range ({dur:.1f}s)'
    return None


def _record_instagram_history(
    record: dict[str, Any],
    *,
    history_path: Path = DEFAULT_INSTAGRAM_HISTORY_PATH,
) -> None:
    entries: list[dict] = []
    if history_path.exists():
        try:
            loaded = json.loads(history_path.read_text(encoding='utf-8'))
            if isinstance(loaded, list):
                entries = [row for row in loaded if isinstance(row, dict)]
        except (OSError, json.JSONDecodeError):
            entries = []
    media_id = str(record.get('media_id') or '').strip()
    if media_id and any(str(e.get('media_id') or '').strip() == media_id for e in entries):
        return
    entries.append(record)
    atomic_write_text(history_path, json.dumps(entries, indent=2) + '\n')


def upload_instagram_reel(
    video_path: Path | None,
    script_data: dict,
    theme_cfg: dict,
    *,
    video_format: str | None = None,
    topic: dict | None = None,
    video_url: str | None = None,
    history_path: Path = DEFAULT_INSTAGRAM_HISTORY_PATH,
    poll_interval_sec: float = 5.0,
    max_poll_attempts: int = 60,
    record_history: bool = True,
    sleep_fn: Any = time.sleep,
) -> dict[str, Any]:
    """Publish a 9:16 Reel to Instagram via Meta Graph API (Unified Login)."""
    token = os.environ.get('META_ACCESS_TOKEN', '').strip()
    ig_account_id = os.environ.get('META_IG_ACCOUNT_ID', '').strip()
    if not token or not ig_account_id:
        print('Instagram publish skipped: missing META_ACCESS_TOKEN or META_IG_ACCOUNT_ID.', flush=True)
        return {'platform': 'instagram', 'status': 'skipped', 'reason': 'missing_meta_secrets'}

    fmt = normalize_video_format(video_format, script_data)
    skip_reason = _check_reels_media_compatibility(video_path, fmt, video_url)
    if skip_reason:
        print(f'Instagram publish skipped: {skip_reason}.', flush=True)
        return {'platform': 'instagram', 'status': 'skipped', 'reason': skip_reason}

    caption = build_instagram_caption(script_data, theme_cfg, topic=topic, history_path=history_path)
    graph_base = _resolve_graph_base(token)
    version = graph_base.rsplit('/', 1)[-1]

    # Step 1: Create REELS container.
    create_payload: dict[str, str] = {
        'media_type': 'REELS',
        'caption': caption,
        'share_to_feed': 'true',
        'access_token': token,
    }
    if video_url:
        create_payload['video_url'] = video_url
    else:
        create_payload['upload_type'] = 'resumable'

    container_resp = _http_json(
        f'{graph_base}/{ig_account_id}/media',
        method='POST',
        form_data=create_payload,
        sleep_fn=sleep_fn,
    )
    container_id = str(container_resp.get('id') or '').strip()
    if not container_id:
        raise InstagramPublishError('Meta Graph API returned no container id for REELS upload.')

    # Step 2: Upload local MP4 binary when using resumable upload.
    if not video_url:
        assert video_path is not None
        video_bytes = video_path.read_bytes()
        upload_uri = str(
            container_resp.get('uri')
            or f'https://rupload.facebook.com/ig-api-upload/{version}/{container_id}'
        ).strip()
        upload_resp = _http_json(
            upload_uri,
            method='POST',
            headers={
                'Authorization': f'OAuth {token}',
                'offset': '0',
                'file_size': str(len(video_bytes)),
                'Content-Type': 'application/octet-stream',
            },
            raw_body=video_bytes,
            timeout_sec=180.0,
            sleep_fn=sleep_fn,
        )
        if upload_resp.get('success') is False:
            raise InstagramPublishError(f'Resumable binary upload failed for container {container_id}: {upload_resp}')

    # Step 3: Poll container status_code until FINISHED.
    status_url = f'{graph_base}/{container_id}?{urlencode({"fields": "status_code,status", "access_token": token})}'
    status_code = ''
    for attempt in range(max_poll_attempts):
        status_resp = _http_json(status_url, method='GET', sleep_fn=sleep_fn)
        status_code = str(status_resp.get('status_code') or '').strip().upper()
        if status_code == 'FINISHED':
            break
        if status_code == 'PUBLISHED':
            break
        if status_code in ('ERROR', 'EXPIRED'):
            detail = status_resp.get('status') or status_code
            raise InstagramPublishError(f'Instagram container {container_id} failed processing ({detail}).')
        if attempt + 1 < max_poll_attempts and poll_interval_sec > 0:
            sleep_fn(poll_interval_sec)
    else:
        raise InstagramPublishError(
            f'Timed out waiting for Instagram container {container_id} to reach FINISHED (last={status_code or "unknown"}).'
        )

    # Step 4: Publish the finished container via media_publish (unless already published).
    if status_code == 'PUBLISHED':
        media_id = container_id
    else:
        publish_resp = _http_json(
            f'{graph_base}/{ig_account_id}/media_publish',
            method='POST',
            form_data={
                'creation_id': container_id,
                'access_token': token,
            },
            sleep_fn=sleep_fn,
        )
        media_id = str(publish_resp.get('id') or '').strip()
        if not media_id:
            raise InstagramPublishError(f'Meta media_publish returned no media id for container {container_id}.')

    result: dict[str, Any] = {
        'platform': 'instagram',
        'status': 'published',
        'media_id': media_id,
        'container_id': container_id,
        'title': strip_channel_suffix(_clean_text(str(script_data.get('title', '')))),
        'caption': caption,
        'topic_id': str((topic or {}).get('id') or script_data.get('topic_id') or '').strip(),
        'publish_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
    }
    if record_history:
        _record_instagram_history(result, history_path=history_path)
    return result
