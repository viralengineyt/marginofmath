"""Instagram Reels publisher using Meta's Graph API (Unified Login)."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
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
    has_ai_cliche,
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
from engine.renderer.design_tokens import ffmpeg_bin, probe_media

DEFAULT_INSTAGRAM_HISTORY_PATH = Path('memory/instagram.json')
DEFAULT_META_API_VERSION = 'v27.0'
DEFAULT_META_GRAPH_BASE = 'https://graph.facebook.com'
LOGIN_FLOW_HOSTS: dict[str, str] = {
    'unified_login': 'https://graph.facebook.com',
    'facebook_login': 'https://graph.facebook.com',
    'instagram_login': 'https://graph.instagram.com',
}
MAX_INSTAGRAM_CAPTION_CHARS = 2200
MAX_REELS_DURATION_SEC = 900.0
MIN_REELS_DURATION_SEC = 3.0

_RATE_LIMIT_ERROR_CODES = frozenset({4, 17, 32, 613})
_AUTH_ERROR_CODES = frozenset({10, 102, 190, 200})
_TRANSIENT_META_CODES = frozenset({1, 2, 9007})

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

    def __init__(self, message: str, *, transient: bool = False, error_code: int | None = None) -> None:
        super().__init__(_redact_secrets(message))
        self.transient = transient
        self.error_code = error_code


class InstagramAuthError(InstagramPublishError):
    """Raised on missing, invalid, expired, or unassigned Meta Unified Login credentials."""


def normalize_meta_token(raw_token: str) -> str:
    """Strip accidental 'Bearer ' or 'OAuth ' scheme prefixes from pasted secrets."""
    token = (raw_token or '').strip()
    lowered = token.lower()
    if lowered.startswith('bearer '):
        return token[7:].strip()
    if lowered.startswith('oauth '):
        return token[6:].strip()
    return token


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
    if has_ai_cliche(text):
        return 'Instagram caption contains robotic AI clichés.'
    if len(re.findall(r'#\w+', text)) > 3:
        return 'Instagram caption exceeds 3 hashtags (avoid hashtag walls).'
    body_without_tags = re.sub(r'#\w+', '', text)
    if body_without_tags.count('?') > 1:
        return 'Instagram caption must not stack multiple CTA questions.'
    return ''


def _first_sentence_clean(text: str) -> str:
    parts = re.split(r'(?<=[.!?])\s+', (text or '').strip(), maxsplit=1)
    return parts[0].strip() if parts and parts[0].strip() else ''


def build_instagram_caption(
    script_data: dict,
    theme_cfg: dict,
    *,
    topic: dict | None = None,
    history_path: Path | None = None,
) -> str:
    """Build a tight, save-worthy 1-2 sentence Instagram Reels caption without YouTube references or hashtag walls."""
    cfg = theme_cfg.get('publishing') or {}
    title = sanitize_instagram_caption(strip_channel_suffix(str(script_data.get('title', ''))))
    summary = sanitize_instagram_caption(str(script_data.get('description', '')))
    custom_ig = sanitize_instagram_caption(str(script_data.get('instagram_caption', '')))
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
    if custom_ig:
        parts.append(custom_ig)
        if takeaway and not takeaway.endswith('?') and takeaway.casefold() not in custom_ig.casefold():
            parts.append(takeaway if takeaway.casefold().startswith('margin rule') else f'Margin Rule: {takeaway}')
    else:
        lead_sentence = _first_sentence_clean(summary) or title
        if lead_sentence:
            parts.append(lead_sentence)
        if takeaway and not takeaway.endswith('?') and takeaway.casefold() not in (lead_sentence or '').casefold():
            if takeaway.casefold().startswith('margin rule'):
                parts.append(takeaway)
            else:
                tpl = _TAKEAWAY_TEMPLATES[seed % len(_TAKEAWAY_TEMPLATES)]
                parts.append(tpl.format(rule=takeaway))

    pillar_tags = _rotate_list(list(_PILLAR_HASHTAGS.get(pillar, _PILLAR_HASHTAGS['behavioral_trap'])), seed)
    candidates = ['#MarginOfMath', '#Reels', *pillar_tags[:1]]
    hashtags: list[str] = []
    seen: set[str] = set()
    for tag in candidates:
        if tag.casefold() == '#shorts':
            continue
        key = tag.casefold()
        if key not in seen:
            seen.add(key)
            hashtags.append(tag)
        if len(hashtags) >= 3:
            break

    disclaimer = sanitize_instagram_caption(
        str(cfg.get('instagram_disclaimer') or 'Educational money math only — not financial advice.')
    )
    footer_parts = [p for p in (disclaimer, ' '.join(hashtags)) if p]
    footer = '\n\n'.join(footer_parts)

    body = ' '.join(part for part in parts if part)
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
    flow = os.environ.get('META_LOGIN_FLOW', '').strip().lower()
    if flow:
        if flow not in LOGIN_FLOW_HOSTS:
            raise InstagramAuthError(f"Unsupported META_LOGIN_FLOW '{flow}'. Must be one of {list(LOGIN_FLOW_HOSTS)}.")
        host = LOGIN_FLOW_HOSTS[flow]
    elif token.startswith(('IG', 'IGA')):
        host = LOGIN_FLOW_HOSTS['instagram_login']
    else:
        host = LOGIN_FLOW_HOSTS['unified_login']
    return f'{host}/{version}'


def _parse_meta_error(raw_body: bytes | dict[str, Any], status: int) -> tuple[str, int | None, bool, bool]:
    """Return (message, error_code, is_auth_error, is_transient)."""
    payload: dict[str, Any] = {}
    text = ''
    if isinstance(raw_body, dict):
        payload = raw_body
    else:
        text = raw_body.decode('utf-8', errors='replace')
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                payload = parsed
        except json.JSONDecodeError:
            payload = {}

    err = payload.get('error')
    if isinstance(err, dict):
        msg = str(err.get('message') or text or f'Meta API HTTP {status}')
        code_raw = err.get('code')
        code = int(code_raw) if isinstance(code_raw, int) or (isinstance(code_raw, str) and code_raw.isdigit()) else None
        subcode = err.get('error_subcode')
        is_auth = status in (401, 403) or (code in _AUTH_ERROR_CODES if code is not None else False)
        is_rate = status == 429 or (code in _RATE_LIMIT_ERROR_CODES if code is not None else False)
        is_transient = is_rate or status in _TRANSIENT_HTTP_STATUS or (code in _TRANSIENT_META_CODES if code is not None else False)
        return f'HTTP {status} (code={code}, subcode={subcode}): {msg}', code, is_auth, is_transient

    is_auth = status in (401, 403)
    is_transient = status in _TRANSIENT_HTTP_STATUS
    return f'HTTP {status}: {text[:400]}', None, is_auth, is_transient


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

    std_headers = {k: v for k, v in req_headers.items() if k and k[0].isupper() and '_' not in k}
    exact_headers = {k: v for k, v in req_headers.items() if k not in std_headers}

    last_exc: Exception | None = None
    for attempt in range(max_retries):
        req = Request(url, data=body_bytes, headers=std_headers, method=method)
        for k, v in exact_headers.items():
            # Preserve exact lowercase header names such as 'offset' and 'file_size' for rupload.facebook.com.
            req.headers[k] = v
        try:
            with urlopen(req, timeout=timeout_sec) as resp:
                raw = resp.read()
                parsed = json.loads(raw.decode('utf-8')) if raw else {}
                if isinstance(parsed, dict) and 'error' in parsed:
                    detail, code, is_auth, is_transient = _parse_meta_error(parsed, getattr(resp, 'status', 200))
                    if is_auth:
                        raise InstagramAuthError(detail, error_code=code)
                    last_exc = InstagramPublishError(detail, transient=is_transient, error_code=code)
                    if is_transient and attempt + 1 < max_retries:
                        sleep_fn(1.5 * (attempt + 1))
                        continue
                    raise last_exc
                return parsed
        except HTTPError as exc:
            err_body = exc.read() if hasattr(exc, 'read') else b''
            detail, code, is_auth, is_transient = _parse_meta_error(err_body, exc.code)
            if is_auth:
                raise InstagramAuthError(detail, error_code=code) from exc
            last_exc = InstagramPublishError(detail, transient=is_transient, error_code=code)
            if is_transient and attempt + 1 < max_retries:
                sleep_fn(1.5 * (attempt + 1))
                continue
            raise last_exc from exc
        except (URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_exc = InstagramPublishError(f'Meta Graph API request failed: {exc}', transient=True)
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


def validate_meta_credentials(
    *,
    ig_account_id: str | None = None,
    access_token: str | None = None,
    login_flow: str | None = None,
) -> dict[str, Any]:
    """Validate Meta Unified Login (or Instagram/Facebook Login) credentials against Graph API."""
    token = normalize_meta_token(access_token if access_token is not None else os.environ.get('META_ACCESS_TOKEN', ''))
    account_id = (ig_account_id if ig_account_id is not None else os.environ.get('META_IG_ACCOUNT_ID', '')).strip()
    if not token:
        raise InstagramAuthError('META_ACCESS_TOKEN is not configured.')
    if not account_id:
        raise InstagramAuthError('META_IG_ACCOUNT_ID is not configured.')

    flow = (login_flow or os.environ.get('META_LOGIN_FLOW', '')).strip().lower()
    if not flow:
        flow = 'instagram_login' if token.startswith(('IG', 'IGA')) else 'unified_login'
    graph_base = _resolve_graph_base(token)
    auth_headers = {'Authorization': f'Bearer {token}'}

    if flow != 'unified_login':
        resp = _http_json(
            f'{graph_base}/{account_id}?{urlencode({"fields": "id,username"})}',
            method='GET',
            headers=auth_headers,
        )
        if not resp.get('id'):
            raise InstagramAuthError('Credential check did not return an Instagram account ID.')
        return {'id': str(resp['id']), 'username': resp.get('username'), 'login_flow': flow}

    # Unified Login tokens represent a Business Integration System User.
    system_user = _http_json(
        f'{graph_base}/me?{urlencode({"fields": "id"})}',
        method='GET',
        headers=auth_headers,
    )
    system_user_id = str(system_user.get('id') or '').strip()
    if not system_user_id:
        raise InstagramAuthError('Unified Login token did not resolve to a Business Integration System User.')

    assigned = _http_json(
        f'{graph_base}/me/assigned_instagram_accounts',
        method='GET',
        headers=auth_headers,
    )
    accounts = assigned.get('data') or []
    target = next((acc for acc in accounts if isinstance(acc, dict) and str(acc.get('id') or '') == account_id), None)
    if target is None:
        available = [str(acc.get('id')) for acc in accounts if isinstance(acc, dict) and acc.get('id')]
        raise InstagramAuthError(
            'Unified Login token is valid, but META_IG_ACCOUNT_ID is not among assigned Instagram accounts '
            f'(assigned={available or "none"}). Check Business Portfolio assets and instagram_basic permission.'
        )
    return {
        'id': str(target.get('id')),
        'username': target.get('username'),
        'system_user_id': system_user_id,
        'login_flow': 'unified_login',
    }


def _prepare_reels_mp4(video_path: Path, work_dir: Path) -> Path:
    """Normalize local MP4 for Meta rupload ingest (48kHz AAC, closed 2s GOP, +faststart)."""
    if video_path.stat().st_size <= 1024:
        return video_path
    out_path = work_dir / 'reels_normalized.mp4'
    cmd = [
        ffmpeg_bin(), '-hide_banner', '-loglevel', 'error', '-y',
        '-i', str(video_path),
        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23',
        '-profile:v', 'high', '-level', '4.1', '-pix_fmt', 'yuv420p',
        '-r', '30', '-g', '60', '-keyint_min', '60', '-sc_threshold', '0',
        '-maxrate', '2500k', '-bufsize', '5M',
        '-c:a', 'aac', '-ar', '48000', '-ac', '2', '-b:a', '128k',
        '-movflags', '+faststart', '-shortest',
        str(out_path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, check=False, timeout=180)
        if proc.returncode == 0 and out_path.exists() and out_path.stat().st_size > 0:
            return out_path
    except Exception:
        pass
    return video_path


def _upload_to_r2_public_url(video_path: Path) -> str | None:
    """Optionally upload video to Cloudflare R2 via pure-stdlib AWS SigV4 when R2_* env vars are set."""
    account_id = os.environ.get('R2_ACCOUNT_ID', '').strip()
    access_key = os.environ.get('R2_ACCESS_KEY_ID', '').strip()
    secret_key = os.environ.get('R2_SECRET_ACCESS_KEY', '').strip()
    bucket = os.environ.get('R2_BUCKET', '').strip()
    public_base = os.environ.get('R2_PUBLIC_BASE_URL', '').strip().rstrip('/')
    if not (account_id and access_key and secret_key and bucket and public_base):
        return None

    payload = video_path.read_bytes()
    payload_hash = hashlib.sha256(payload).hexdigest()
    now = datetime.now(timezone.utc)
    amz_date = now.strftime('%Y%m%dT%H%M%SZ')
    date_stamp = now.strftime('%Y%m%d')
    object_key = f'reels/{date_stamp}/{amz_date}-{payload_hash[:10]}.mp4'
    host = f'{account_id}.r2.cloudflarestorage.com'
    canonical_uri = f'/{bucket}/{object_key}'
    canonical_headers = (
        f'host:{host}\n'
        f'x-amz-content-sha256:{payload_hash}\n'
        f'x-amz-date:{amz_date}\n'
    )
    signed_headers = 'host;x-amz-content-sha256;x-amz-date'
    canonical_req = f'PUT\n{canonical_uri}\n\n{canonical_headers}\n{signed_headers}\n{payload_hash}'
    scope = f'{date_stamp}/auto/s3/aws4_request'
    string_to_sign = f'AWS4-HMAC-SHA256\n{amz_date}\n{scope}\n{hashlib.sha256(canonical_req.encode()).hexdigest()}'

    def _sign(key: bytes, msg: str) -> bytes:
        return hmac.new(key, msg.encode('utf-8'), hashlib.sha256).digest()

    signing_key = _sign(_sign(_sign(_sign(f'AWS4{secret_key}'.encode('utf-8'), date_stamp), 'auto'), 's3'), 'aws4_request')
    signature = hmac.new(signing_key, string_to_sign.encode('utf-8'), hashlib.sha256).hexdigest()
    auth_header = f'AWS4-HMAC-SHA256 Credential={access_key}/{scope}, SignedHeaders={signed_headers}, Signature={signature}'

    req = Request(
        f'https://{host}{canonical_uri}',
        data=payload,
        method='PUT',
        headers={
            'Content-Type': 'video/mp4',
            'x-amz-content-sha256': payload_hash,
            'x-amz-date': amz_date,
            'Authorization': auth_header,
        },
    )
    with urlopen(req, timeout=180) as resp:
        if resp.status not in (200, 201, 204):
            raise InstagramPublishError(f'R2 upload failed with HTTP {resp.status}.')
    return f'{public_base}/{object_key}'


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
    verify_credentials: bool = False,
    sleep_fn: Any = time.sleep,
) -> dict[str, Any]:
    """Publish a 9:16 Reel to Instagram via Meta Graph API (Unified Login)."""
    token = normalize_meta_token(os.environ.get('META_ACCESS_TOKEN', ''))
    ig_account_id = os.environ.get('META_IG_ACCOUNT_ID', '').strip()
    if not token or not ig_account_id:
        print('Instagram publish skipped: missing META_ACCESS_TOKEN or META_IG_ACCOUNT_ID.', flush=True)
        return {'platform': 'instagram', 'status': 'skipped', 'reason': 'missing_meta_secrets'}

    fmt = normalize_video_format(video_format, script_data)
    skip_reason = _check_reels_media_compatibility(video_path, fmt, video_url)
    if skip_reason:
        print(f'Instagram publish skipped: {skip_reason}.', flush=True)
        return {'platform': 'instagram', 'status': 'skipped', 'reason': skip_reason}

    if verify_credentials:
        validate_meta_credentials(ig_account_id=ig_account_id, access_token=token)

    caption = build_instagram_caption(script_data, theme_cfg, topic=topic, history_path=history_path)
    graph_base = _resolve_graph_base(token)
    version = graph_base.rsplit('/', 1)[-1]
    auth_headers = {'Authorization': f'Bearer {token}'}

    resolved_video_url = (video_url or '').strip()
    if not resolved_video_url and video_path is not None:
        resolved_video_url = _upload_to_r2_public_url(video_path) or ''

    # Step 1 & 2: Create REELS container (via video_url or resumable rupload).
    def _create_container(*, use_resumable: bool) -> tuple[str, str]:
        payload: dict[str, str] = {
            'media_type': 'REELS',
            'caption': caption,
            'share_to_feed': 'true',
        }
        if use_resumable:
            payload['upload_type'] = 'resumable'
        else:
            payload['video_url'] = resolved_video_url
        resp = _http_json(
            f'{graph_base}/{ig_account_id}/media',
            method='POST',
            headers=auth_headers,
            form_data=payload,
            sleep_fn=sleep_fn,
        )
        cid = str(resp.get('id') or '').strip()
        if not cid:
            raise InstagramPublishError('Meta Graph API returned no container id for REELS upload.')
        uri = str(resp.get('uri') or f'https://rupload.facebook.com/ig-api-upload/{version}/{cid}').strip()
        return cid, uri

    pre_polled_status = ''
    if resolved_video_url:
        container_id, _ = _create_container(use_resumable=False)
    else:
        assert video_path is not None
        with TemporaryDirectory(prefix='marginofmath-ig-reels-') as tmp_dir:
            upload_file = _prepare_reels_mp4(video_path, Path(tmp_dir))
            video_bytes = upload_file.read_bytes()

        def _check_container_recovered(cid: str, label: str) -> str:
            """Poll container after rupload ProcessingFailedError in case async processing finished."""
            url = f'{graph_base}/{cid}?{urlencode({"fields": "status_code,status"})}'
            for p_idx in range(min(max_poll_attempts, 12)):
                try:
                    c_stat = _http_json(url, method='GET', headers=auth_headers, max_retries=1, sleep_fn=sleep_fn)
                except Exception as diag_exc:
                    print(f'[ig-rupload] {label}_poll_err={diag_exc}', flush=True)
                    return ''
                sc = str(c_stat.get('status_code') or '').strip().upper()
                if p_idx == 0 or sc != 'IN_PROGRESS':
                    print(f'[ig-rupload] {label}_status={c_stat}', flush=True)
                if sc in ('FINISHED', 'PUBLISHED', 'ERROR', 'EXPIRED'):
                    return sc
                if p_idx + 1 < min(max_poll_attempts, 12) and poll_interval_sec > 0:
                    sleep_fn(poll_interval_sec)
            return ''

        container_id, upload_uri = _create_container(use_resumable=True)
        print(f'[ig-rupload] container={container_id} uri={upload_uri} bytes={len(video_bytes)}', flush=True)
        try:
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
        except InstagramPublishError as first_exc:
            if 'ProcessingFailedError' not in str(first_exc):
                raise
            recovered = _check_container_recovered(container_id, 'attempt1')
            if recovered in ('FINISHED', 'PUBLISHED'):
                pre_polled_status = recovered
                upload_resp = {'success': True}
            else:
                # Retry once on a fresh container using Bearer auth with application/octet-stream (Unified Login fallback).
                container_id, upload_uri = _create_container(use_resumable=True)
                print(f'[ig-rupload] retry container={container_id} uri={upload_uri} bytes={len(video_bytes)}', flush=True)
                try:
                    upload_resp = _http_json(
                        upload_uri,
                        method='POST',
                        headers={
                            'Authorization': f'Bearer {token}',
                            'offset': '0',
                            'file_size': str(len(video_bytes)),
                            'Content-Type': 'application/octet-stream',
                        },
                        raw_body=video_bytes,
                        timeout_sec=180.0,
                        sleep_fn=sleep_fn,
                    )
                except InstagramPublishError as second_exc:
                    if 'ProcessingFailedError' in str(second_exc):
                        recovered2 = _check_container_recovered(container_id, 'attempt2')
                        if recovered2 in ('FINISHED', 'PUBLISHED'):
                            pre_polled_status = recovered2
                            upload_resp = {'success': True}
                        else:
                            raise second_exc
                    else:
                        raise
        if upload_resp.get('success') is False:
            raise InstagramPublishError(f'Resumable binary upload failed for container {container_id}: {upload_resp}')

    # Step 3: Poll container status_code until FINISHED.
    status_url = f'{graph_base}/{container_id}?{urlencode({"fields": "status_code,status"})}'
    status_code = pre_polled_status if not resolved_video_url and video_path is not None else ''
    for attempt in range(max_poll_attempts):
        if status_code in ('FINISHED', 'PUBLISHED'):
            break
        status_resp = _http_json(status_url, method='GET', headers=auth_headers, sleep_fn=sleep_fn)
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
            headers=auth_headers,
            form_data={'creation_id': container_id},
            sleep_fn=sleep_fn,
        )
        media_id = str(publish_resp.get('id') or '').strip()
        if not media_id:
            raise InstagramPublishError(f'Meta media_publish returned no media id for container {container_id}.')

    permalink = ''
    published_ts = ''
    try:
        details = _http_json(
            f'{graph_base}/{media_id}?{urlencode({"fields": "id,permalink,timestamp"})}',
            method='GET',
            headers=auth_headers,
            max_retries=1,
            sleep_fn=sleep_fn,
        )
        permalink = str(details.get('permalink') or '').strip()
        published_ts = str(details.get('timestamp') or '').strip()
    except Exception:
        pass

    result: dict[str, Any] = {
        'platform': 'instagram',
        'status': 'published',
        'media_id': media_id,
        'container_id': container_id,
        'title': strip_channel_suffix(_clean_text(str(script_data.get('title', '')))),
        'caption': caption,
        'topic_id': str((topic or {}).get('id') or script_data.get('topic_id') or '').strip(),
        'publish_at': published_ts or datetime.now(timezone.utc).isoformat(timespec='seconds'),
    }
    if permalink:
        result['permalink'] = permalink
    if record_history:
        _record_instagram_history(result, history_path=history_path)
    return result
