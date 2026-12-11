"""Open-weight model router for free hosted OpenAI-compatible APIs.

Adapted from dataaimentor/guides (agents/llm.py): supports GitHub Models
(github.token / GITHUB_MODELS_TOKEN), OVHcloud AI Endpoints (keyless), Groq,
NVIDIA NIM, Cloudflare Workers AI, Mistral, SambaNova, OpenRouter (:free),
Z.ai, and Google open-weight Gemma models.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import time
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import yaml

ENDPOINTS: dict[str, tuple[str, str]] = {
    'github': ('https://models.github.ai/inference/chat/completions', 'GITHUB_MODELS_TOKEN'),
    'groq': ('https://api.groq.com/openai/v1/chat/completions', 'GROQ_API_KEY'),
    'cerebras': ('https://api.cerebras.ai/v1/chat/completions', 'CEREBRAS_API_KEY'),
    'nvidia': ('https://integrate.api.nvidia.com/v1/chat/completions', 'NVIDIA_API_KEY'),
    'cloudflare': ('https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1/chat/completions', 'CLOUDFLARE_API_TOKEN'),
    'openrouter': ('https://openrouter.ai/api/v1/chat/completions', 'OPENROUTER_API_KEY'),
    'huggingface': ('https://router.huggingface.co/v1/chat/completions', 'HF_TOKEN'),
    'mistral': ('https://api.mistral.ai/v1/chat/completions', 'MISTRAL_API_KEY'),
    'sambanova': ('https://api.sambanova.ai/v1/chat/completions', 'SAMBANOVA_API_KEY'),
    'cohere': ('https://api.cohere.ai/compatibility/v1/chat/completions', 'COHERE_API_KEY'),
    'zai': ('https://api.z.ai/api/paas/v4/chat/completions', 'ZAI_API_KEY'),
    'google': ('https://generativelanguage.googleapis.com/v1beta/openai/chat/completions', 'GEMINI_API_KEY'),
    'ovh': ('https://oai.endpoints.kepler.ai.cloud.ovh.net/v1/chat/completions', 'OVH_AI_ENDPOINTS_ACCESS_TOKEN'),
}

KEYLESS_PROVIDERS = frozenset({'ovh'})
ANON_TOKEN = 'anonymous'

MODEL_LISTS: dict[str, str] = {
    'groq': 'https://api.groq.com/openai/v1/models',
    'cerebras': 'https://api.cerebras.ai/v1/models',
    'nvidia': 'https://integrate.api.nvidia.com/v1/models',
    'huggingface': 'https://router.huggingface.co/v1/models',
    'mistral': 'https://api.mistral.ai/v1/models',
    'sambanova': 'https://api.sambanova.ai/v1/models',
    'google': 'https://generativelanguage.googleapis.com/v1beta/openai/models',
    'cloudflare': 'https://api.cloudflare.com/client/v4/accounts/{account}/ai/models/search?task=Text%20Generation&per_page=100',
    'ovh': 'https://oai.endpoints.kepler.ai.cloud.ovh.net/v1/models',
}

NOT_CHAT_MARKERS = (
    'embed', 'rerank', 'guard', 'safeguard', 'whisper', 'tts', 'orpheus',
    'reward', 'retriev', 'parse', 'ocr', 'clip', 'speech', 'audio', 'lora',
    'diffusion', 'flux', '-base', 'medium', 'bge-', 'bge_', 'e5-', 'minilm',
    'nomic', 'mxbai', 'colbert',
)

OPEN_FAMILIES = (
    'llama', 'qwen', 'deepseek', 'mistral', 'mixtral', 'gemma', 'gpt-oss',
    'glm', 'minimax', 'nemotron', 'phi', 'kimi', 'command', 'granite',
)

NO_SYSTEM_PROVIDERS = frozenset({'google'})
MAX_TOKENS_BY_PROVIDER = {'groq': 8000, 'openrouter': 8000}

DAILY_CAP_MARKERS: dict[str, tuple[str, ...]] = {
    'cloudflare': ('4006', 'daily free allocation'),
    'openrouter': ('free-models-per-day', 'free model requests per day'),
    'nvidia': ('per day', 'daily limit', 'credits'),
    'mistral': ('per month', 'monthly', 'per day'),
    'sambanova': ('per day', 'daily'),
    'cerebras': ('per day', 'daily', 'quota'),
    'huggingface': ('monthly', 'credits', 'rate limit'),
    'cohere': ('trial', 'rate limit', 'monthly'),
    'zai': ('per day', 'daily', 'insufficient balance'),
}

_exhausted_providers: set[str] = set()
_openrouter_cache: dict[str, list[str]] = {}
_model_list_cache: dict[str, list[str]] = {}


class OpenLLMError(RuntimeError):
    """Raised when an open-weight provider request fails."""


def reset_runtime_caches() -> None:
    """Reset per-process provider exhaustion and auto-discovery caches (for tests)."""
    _exhausted_providers.clear()
    _openrouter_cache.clear()
    _model_list_cache.clear()


def is_open_model(model: str) -> bool:
    """Return True if model belongs to an allowed open-weight family or auto-discovery alias."""
    m = (model or '').strip().lower()
    if not m:
        return False
    if m == 'auto' or m.startswith('auto-free'):
        return True
    return any(fam in m for fam in OPEN_FAMILIES)


def _provider_token(provider: str) -> str:
    if provider == 'github':
        return (os.environ.get('GITHUB_MODELS_TOKEN') or os.environ.get('GITHUB_TOKEN') or '').strip()
    _, env_var = ENDPOINTS[provider]
    tok = os.environ.get(env_var, '').strip()
    if tok:
        return tok
    return ANON_TOKEN if provider in KEYLESS_PROVIDERS else ''


def _provider_url(provider: str, template: str) -> str:
    if '{account}' not in template:
        return template
    account = os.environ.get('CLOUDFLARE_ACCOUNT_ID', '').strip()
    return template.replace('{account}', account) if account else ''


def _openrouter_free_models() -> list[str]:
    if 'text' not in _openrouter_cache:
        try:
            req = Request(
                'https://openrouter.ai/api/v1/models',
                headers={'User-Agent': 'marginofmath-open-llm'},
            )
            with urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode('utf-8')).get('data', [])
            models = [
                m['id']
                for m in data
                if isinstance(m, dict)
                and ':free' in str(m.get('id', ''))
                and is_open_model(str(m.get('id', '')))
                and not any(bad in str(m.get('id', '')).lower() for bad in NOT_CHAT_MARKERS)
            ]
            _openrouter_cache['text'] = models[:12]
        except Exception:
            _openrouter_cache['text'] = []
    return list(_openrouter_cache['text'])


def _discover_provider_models(provider: str, limit: int = 8) -> list[str]:
    if provider not in MODEL_LISTS:
        return []
    if provider not in _model_list_cache:
        tok = _provider_token(provider)
        url = _provider_url(provider, MODEL_LISTS[provider])
        if not tok or not url:
            _model_list_cache[provider] = []
            return []
        headers = {'User-Agent': 'marginofmath-open-llm'}
        if tok != ANON_TOKEN:
            headers['Authorization'] = f'Bearer {tok}'
        try:
            req = Request(url, headers=headers)
            with urlopen(req, timeout=20) as resp:
                raw = json.loads(resp.read().decode('utf-8'))
            rows = raw.get('data') or raw.get('result') or []
            found: list[str] = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                mid = str(row.get('id') or row.get('name') or '').strip()
                if not mid or not is_open_model(mid):
                    continue
                if any(bad in mid.lower() for bad in NOT_CHAT_MARKERS):
                    continue
                if mid not in found:
                    found.append(mid)
            _model_list_cache[provider] = found[:limit]
        except Exception:
            _model_list_cache[provider] = []
    return list(_model_list_cache[provider])


def load_open_chains(models_cfg_path: Path = Path('config/models.yaml')) -> dict[str, list[dict[str, str]]]:
    """Load open-source model chains from config/models.yaml, with sensible defaults."""
    default_chain = [
        {'provider': 'groq', 'model': 'openai/gpt-oss-120b'},
        {'provider': 'groq', 'model': 'llama-3.3-70b-versatile'},
        {'provider': 'github', 'model': 'meta/llama-3.3-70b-instruct'},
        {'provider': 'github', 'model': 'openai/gpt-oss-120b'},
        {'provider': 'nvidia', 'model': 'deepseek-ai/deepseek-v3.2'},
        {'provider': 'openrouter', 'model': 'auto-free'},
        {'provider': 'mistral', 'model': 'mistral-small-latest'},
        {'provider': 'sambanova', 'model': 'Meta-Llama-3.3-70B-Instruct'},
        {'provider': 'cloudflare', 'model': '@cf/meta/llama-3.3-70b-instruct-fp8-fast'},
        {'provider': 'google', 'model': 'gemma-3-27b-it'},
        {'provider': 'ovh', 'model': 'auto'},
    ]
    if models_cfg_path.exists():
        try:
            cfg = yaml.safe_load(models_cfg_path.read_text(encoding='utf-8')) or {}
            chains = cfg.get('open_chains')
            if isinstance(chains, dict) and chains:
                return chains
        except Exception:
            pass
    return {'reasoning': default_chain, 'fast': default_chain}


def resolve_model_entries(
    model_spec: str,
    fallback_spec: str | None = None,
    *,
    models_cfg_path: Path = Path('config/models.yaml'),
) -> list[dict[str, str]]:
    """Expand 'open:<chain>' or '<provider>:<model>' specs into ordered concrete entries."""
    chains = load_open_chains(models_cfg_path)
    raw_entries: list[dict[str, str]] = []

    def _add_spec(spec: str | None) -> None:
        s = (spec or '').strip()
        if not s:
            return
        if s.startswith('open:'):
            chain_name = s.split(':', 1)[1].strip()
            for item in chains.get(chain_name, chains.get('reasoning', [])):
                if isinstance(item, dict) and item.get('provider') and item.get('model'):
                    raw_entries.append({'provider': str(item['provider']), 'model': str(item['model'])})
            return
        if ':' in s:
            prov, mid = s.split(':', 1)
            if prov in ENDPOINTS:
                raw_entries.append({'provider': prov, 'model': mid})

    _add_spec(model_spec)
    _add_spec(fallback_spec)

    resolved: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for entry in raw_entries:
        prov = entry['provider']
        mid = entry['model']
        if prov not in ENDPOINTS:
            continue
        if mid == 'auto-free' and prov == 'openrouter':
            expanded = _openrouter_free_models()
        elif mid == 'auto':
            expanded = _discover_provider_models(prov)
        else:
            expanded = [mid]
        for concrete in expanded:
            if not is_open_model(concrete):
                raise OpenLLMError(f'Refusing non-open-weight model {prov}:{concrete}')
            key = (prov, concrete)
            if key not in seen:
                seen.add(key)
                resolved.append({'provider': prov, 'model': concrete})
    return resolved


def parse_json_object(raw: str) -> dict[str, Any]:
    """Extract and parse one JSON object from raw model output."""
    cleaned = (raw or '').strip()
    if cleaned.startswith('```'):
        lines = cleaned.splitlines()
        cleaned = '\n'.join(lines[1:-1] if lines and lines[-1].strip() == '```' else lines[1:]).strip()
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    start = cleaned.find('{')
    end = cleaned.rfind('}')
    if start != -1 and end > start:
        data = json.loads(cleaned[start:end + 1])
        if isinstance(data, dict):
            return data
    raise json.JSONDecodeError('Expected a JSON object', cleaned, 0)


def _call_openai_chat(
    provider: str,
    model: str,
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.6,
    json_mode: bool = True,
    timeout_sec: int = 60,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> str:
    template, _ = ENDPOINTS[provider]
    url = _provider_url(provider, template)
    token = _provider_token(provider)
    if not url or not token:
        raise OpenLLMError(f'Provider {provider} is not configured.')

    if provider in NO_SYSTEM_PROVIDERS and messages and messages[0].get('role') == 'system':
        sys_txt = messages[0]['content']
        rest = list(messages[1:])
        if rest and rest[0].get('role') == 'user':
            rest[0] = {'role': 'user', 'content': f'{sys_txt}\n\n{rest[0]["content"]}'}
        messages = rest

    headers: dict[str, str] = {
        'Content-Type': 'application/json',
        'User-Agent': 'marginofmath-open-llm',
    }
    if token != ANON_TOKEN:
        headers['Authorization'] = f'Bearer {token}'
    if provider == 'github':
        headers['Accept'] = 'application/vnd.github+json'
        headers['X-GitHub-Api-Version'] = '2022-11-28'
    if provider == 'openrouter':
        headers['HTTP-Referer'] = 'https://github.com/viralengineyt/marginofmath'
        headers['X-Title'] = 'Margin of Math'

    body: dict[str, Any] = {
        'model': model,
        'messages': messages,
        'temperature': temperature,
    }
    if provider in MAX_TOKENS_BY_PROVIDER:
        body['max_tokens'] = MAX_TOKENS_BY_PROVIDER[provider]
    if json_mode:
        body['response_format'] = {'type': 'json_object'}

    last_err: Exception | None = None
    for attempt in range(2):
        req = Request(url, data=json.dumps(body).encode('utf-8'), headers=headers, method='POST')
        try:
            with urlopen(req, timeout=timeout_sec) as resp:
                raw_bytes = resp.read()
            if not raw_bytes or not raw_bytes.strip():
                raise OpenLLMError(f'{provider}/{model} returned an empty HTTP body.')
            payload = json.loads(raw_bytes.decode('utf-8'))
            choices = payload.get('choices') or []
            if not choices:
                raise OpenLLMError(f'{provider}/{model} returned empty choices.')
            content = (choices[0].get('message') or {}).get('content')
            if isinstance(content, list):
                content = ''.join(part.get('text', '') for part in content if isinstance(part, dict))
            if not content or not str(content).strip():
                raise OpenLLMError(f'{provider}/{model} returned empty message content.')
            return str(content).strip()
        except HTTPError as exc:
            raw_err = exc.read().decode('utf-8', errors='replace') if hasattr(exc, 'read') else str(exc)
            lower_err = raw_err.lower()
            last_err = OpenLLMError(f'{provider}/{model} HTTP {exc.code}: {raw_err[:280]}')

            cap_markers = DAILY_CAP_MARKERS.get(provider, ())
            if any(m in lower_err for m in cap_markers):
                _exhausted_providers.add(provider)
                print(f'[open-llm] {provider} daily allowance exhausted; skipping for this run.', flush=True)
                break
            if exc.code == 400 and json_mode and 'response_format' in body:
                body.pop('response_format', None)
                continue
            if exc.code in (401, 402, 403, 404, 413):
                break
            retry_after = 0.0
            try:
                retry_after = float((exc.headers or {}).get('retry-after', '0') or 0)
            except (TypeError, ValueError):
                retry_after = 0.0
            if retry_after > 30:
                break
            if attempt == 0:
                sleep_fn(retry_after or 3.0)
        except json.JSONDecodeError as exc:
            raise OpenLLMError(f'{provider}/{model} returned non-JSON response: {exc}') from exc
        except (URLError, TimeoutError, OpenLLMError) as exc:
            last_err = OpenLLMError(f'{provider}/{model}: {type(exc).__name__}: {exc}')
            if 'empty HTTP body' in str(exc):
                break
            if attempt == 0:
                sleep_fn(2.0)
    raise last_err or OpenLLMError(f'{provider}/{model} failed.')


def generate_open_text(
    *,
    prompt: str,
    model_spec: str,
    fallback_spec: str | None = None,
    system_instruction: str | None = None,
    response_json: bool = False,
    timeout_sec: int = 60,
    max_requests: int = 24,
    repairs_per_model: int = 1,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> str:
    """Query the first available open-weight model across configured free providers."""
    entries = resolve_model_entries(model_spec, fallback_spec)
    if not entries:
        raise OpenLLMError(f'No open-weight model entries resolved for {model_spec!r}.')

    sys_msg = (system_instruction or '').strip()
    if response_json:
        json_rule = 'Reply with one valid JSON object only. No markdown fences, no commentary.'
        sys_msg = f'{sys_msg}\n{json_rule}'.strip() if sys_msg else json_rule

    errors: list[str] = []
    requests_made = 0
    for entry in entries:
        prov = entry['provider']
        mid = entry['model']
        if prov in _exhausted_providers or not _provider_token(prov):
            continue
        if prov == 'cloudflare' and not os.environ.get('CLOUDFLARE_ACCOUNT_ID', '').strip():
            continue

        messages: list[dict[str, str]] = []
        if sys_msg:
            messages.append({'role': 'system', 'content': sys_msg})
        messages.append({'role': 'user', 'content': prompt})

        for _attempt in range(1 + (repairs_per_model if response_json else 0)):
            if requests_made >= max_requests:
                raise OpenLLMError('Open-weight model budget reached: ' + ' | '.join(errors[-4:]))
            requests_made += 1
            try:
                raw = _call_openai_chat(
                    prov,
                    mid,
                    messages,
                    json_mode=response_json,
                    timeout_sec=timeout_sec,
                    sleep_fn=sleep_fn,
                )
                if response_json:
                    parse_json_object(raw)
                return raw
            except Exception as exc:
                errors.append(f'{prov}/{mid}: {exc}')
                print(f'[open-llm] {prov}/{mid} failed: {str(exc)[:220]}', flush=True)
                if isinstance(exc, OpenLLMError):
                    break
                # JSON parse failure: give the same model one repair turn.
                messages = messages + [
                    {'role': 'assistant', 'content': raw[:6000]},
                    {'role': 'user', 'content': f'Invalid JSON ({exc}). Return one valid JSON object only.'},
                ]

    raise OpenLLMError('All open-weight providers failed: ' + ' | '.join(errors[-6:]))
