"""Open-weight model router for free hosted OpenAI-compatible APIs.

Aligned end-to-end with dataaimentor/guides (agents/llm.py & config/pipeline.json):
supports Groq, NVIDIA NIM, Mistral, SambaNova, OpenRouter (:free / auto-free),
Hugging Face Router, Google Gemma, Z.ai, Cerebras, Cloudflare Workers AI, Cohere,
GitHub Models, and keyless OVHcloud AI Endpoints.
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
    'groq': ('https://api.groq.com/openai/v1/chat/completions', 'GROQ_API_KEY'),
    'nvidia': ('https://integrate.api.nvidia.com/v1/chat/completions', 'NVIDIA_API_KEY'),
    'mistral': ('https://api.mistral.ai/v1/chat/completions', 'MISTRAL_API_KEY'),
    'sambanova': ('https://api.sambanova.ai/v1/chat/completions', 'SAMBANOVA_API_KEY'),
    'openrouter': ('https://openrouter.ai/api/v1/chat/completions', 'OPENROUTER_API_KEY'),
    'huggingface': ('https://router.huggingface.co/v1/chat/completions', 'HF_TOKEN'),
    'google': ('https://generativelanguage.googleapis.com/v1beta/openai/chat/completions', 'GEMINI_API_KEY'),
    'zai': ('https://api.z.ai/api/paas/v4/chat/completions', 'ZAI_API_KEY'),
    'cerebras': ('https://api.cerebras.ai/v1/chat/completions', 'CEREBRAS_API_KEY'),
    'cloudflare': ('https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1/chat/completions', 'CLOUDFLARE_API_TOKEN'),
    'cohere': ('https://api.cohere.ai/compatibility/v1/chat/completions', 'COHERE_API_KEY'),
    'github': ('https://models.github.ai/inference/chat/completions', 'GITHUB_MODELS_TOKEN'),
    'ovh': ('https://oai.endpoints.kepler.ai.cloud.ovh.net/v1/chat/completions', 'OVH_AI_ENDPOINTS_ACCESS_TOKEN'),
}

KEYLESS_PROVIDERS = frozenset({'ovh'})
ANON_TOKEN = 'anonymous'

MODEL_LISTS: dict[str, str] = {
    'groq': 'https://api.groq.com/openai/v1/models',
    'nvidia': 'https://integrate.api.nvidia.com/v1/models',
    'mistral': 'https://api.mistral.ai/v1/models',
    'sambanova': 'https://api.sambanova.ai/v1/models',
    'google': 'https://generativelanguage.googleapis.com/v1beta/openai/models',
    'huggingface': 'https://router.huggingface.co/v1/models',
    'cerebras': 'https://api.cerebras.ai/v1/models',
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
    'gpt-oss', 'llama', 'qwen', 'deepseek', 'mistral', 'mixtral', 'gemma',
    'phi', 'glm', 'kimi', 'minimax', 'nemotron', 'olmo', 'granite', 'hermes',
    'dolphin', 'ministral', 'command',
)

NO_SYSTEM_PROVIDERS = frozenset({'google'})
# Keep Groq max_tokens moderate so prompt + max_tokens fits inside 8,000 TPM limits.
MAX_TOKENS_BY_PROVIDER = {'groq': 2500, 'openrouter': 4000}

DAILY_CAP_MARKERS: dict[str, tuple[str, ...]] = {
    'cloudflare': ('4006', 'daily free allocation'),
    'openrouter': ('free-models-per-day', 'free model requests per day'),
    'nvidia': ('per day', 'daily limit', 'credits'),
    'mistral': ('per month', 'monthly', 'per day'),
    'sambanova': ('per day', 'daily'),
    'cerebras': ('per day', 'daily', 'quota'),
    'huggingface': ('monthly', 'credits'),
    'cohere': ('trial', 'monthly'),
    'zai': ('per day', 'daily', 'insufficient balance'),
}

_exhausted_providers: set[str] = set()
_retired_models: set[tuple[str, str]] = set()
# Per-run timeout circuit breaker. Free endpoints (notably NVIDIA) can hang on every call for
# hours; without this, each LLM request re-walks every hanging model and burns ~30s apiece.
_model_timeouts: dict[tuple[str, str], int] = {}
_provider_timeouts: dict[str, int] = {}
MODEL_TIMEOUT_LIMIT = int(os.environ.get('OPEN_LLM_MODEL_TIMEOUT_LIMIT', '2') or 2)
PROVIDER_TIMEOUT_LIMIT = int(os.environ.get('OPEN_LLM_PROVIDER_TIMEOUT_LIMIT', '4') or 4)
_openrouter_cache: dict[str, list[str]] = {}
_model_list_cache: dict[str, list[str]] = {}


class OpenLLMError(RuntimeError):
    """Raised when an open-weight provider request fails."""


def reset_runtime_caches() -> None:
    """Reset per-process provider exhaustion, retired model, and discovery caches."""
    _exhausted_providers.clear()
    _retired_models.clear()
    _model_timeouts.clear()
    _provider_timeouts.clear()
    _openrouter_cache.clear()
    _model_list_cache.clear()


def _record_timeout(provider: str, model: str) -> None:
    """Skip a model (and eventually its provider) for the rest of the run after repeated timeouts."""
    key = (provider, model)
    _model_timeouts[key] = _model_timeouts.get(key, 0) + 1
    _provider_timeouts[provider] = _provider_timeouts.get(provider, 0) + 1
    if _model_timeouts[key] >= MODEL_TIMEOUT_LIMIT and key not in _retired_models:
        _retired_models.add(key)
        print(f'[open-llm] {provider}/{model} timed out {_model_timeouts[key]}x; skipping for this run.', flush=True)
    if _provider_timeouts[provider] >= PROVIDER_TIMEOUT_LIMIT and provider not in _exhausted_providers:
        _exhausted_providers.add(provider)
        print(
            f'[open-llm] {provider} timed out {_provider_timeouts[provider]}x across models; skipping provider for this run.',
            flush=True,
        )


def is_open_model(model: str) -> bool:
    """Return True if model belongs to an allowed open-weight family or auto-discovery alias."""
    m = (model or '').strip().lower()
    if not m:
        return False
    if m == 'auto' or m.startswith('auto-free'):
        return True
    return any(fam in m for fam in OPEN_FAMILIES)


def _family_rank(model_id: str) -> int:
    low = model_id.lower()
    for idx, fam in enumerate(OPEN_FAMILIES):
        if fam in low:
            return idx
    return len(OPEN_FAMILIES)


def _provider_token(provider: str) -> str:
    if provider == 'github':
        return (os.environ.get('GITHUB_MODELS_TOKEN') or os.environ.get('GITHUB_TOKEN') or '').strip()
    if provider == 'cloudflare' and not os.environ.get('CLOUDFLARE_ACCOUNT_ID', '').strip():
        return ''
    _, env_var = ENDPOINTS[provider]
    tok = os.environ.get(env_var, '').strip()
    if tok:
        return tok
    if provider in KEYLESS_PROVIDERS and os.environ.get('AGENT_KEYLESS', '1') != '0':
        return ANON_TOKEN
    return ''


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
                and str(m.get('id', '')).endswith(':free')
                and is_open_model(str(m.get('id', '')))
                and not any(bad in str(m.get('id', '')).lower() for bad in NOT_CHAT_MARKERS)
            ]
            models.sort(key=_family_rank)
            _openrouter_cache['text'] = models[:12]
        except Exception:
            _openrouter_cache['text'] = []
    return list(_openrouter_cache['text'])


def _discover_provider_models(provider: str, limit: int = 12) -> list[str]:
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
                if mid.startswith('models/'):
                    mid = mid[len('models/'):]
                if not mid or not is_open_model(mid):
                    continue
                if any(bad in mid.lower() for bad in NOT_CHAT_MARKERS):
                    continue
                if mid not in found:
                    found.append(mid)
            found.sort(key=_family_rank)
            _model_list_cache[provider] = found[:limit]
        except Exception:
            _model_list_cache[provider] = []
    return list(_model_list_cache[provider])


def load_open_chains(models_cfg_path: Path = Path('config/models.yaml')) -> dict[str, list[dict[str, Any]]]:
    """Load open-source model chains from config/models.yaml, with sensible defaults."""
    default_chain: list[dict[str, Any]] = [
        {'provider': 'groq', 'model': 'qwen/qwen3.8-27b'},
        {'provider': 'groq', 'model': 'openai/gpt-oss-20b'},
        {'provider': 'nvidia', 'model': 'z-ai/glm-5.3-flash'},
        {'provider': 'nvidia', 'model': 'nvidia/nemotron-3-ultra-550b-a55b'},
        {'provider': 'nvidia', 'model': 'auto', 'max': 10},
        {'provider': 'mistral', 'model': 'mistral-small-latest'},
        {'provider': 'mistral', 'model': 'mistral-large-latest'},
        {'provider': 'sambanova', 'model': 'Meta-Llama-3.3-70B-Instruct'},
        {'provider': 'openrouter', 'model': 'auto-free', 'max': 8},
        {'provider': 'huggingface', 'model': 'meta-llama/Llama-3.3-70B-Instruct'},
        {'provider': 'zai', 'model': 'glm-4.7-flash'},
        {'provider': 'google', 'model': 'gemma-4-31b-it'},
        {'provider': 'ovh', 'model': 'auto', 'max': 8},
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
    raw_entries: list[dict[str, Any]] = []

    def _add_spec(spec: str | None) -> None:
        s = (spec or '').strip()
        if not s:
            return
        if s.startswith('open:'):
            chain_name = s.split(':', 1)[1].strip()
            for item in chains.get(chain_name, chains.get('reasoning', [])):
                if isinstance(item, dict) and item.get('provider') and item.get('model'):
                    raw_entries.append(dict(item))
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
        prov = str(entry['provider'])
        mid = str(entry['model'])
        max_n = int(entry.get('max', 8))
        if prov not in ENDPOINTS:
            continue
        if (mid.startswith('auto-free') or mid == 'auto') and (prov in _exhausted_providers or not _provider_token(prov)):
            continue
        if mid.startswith('auto-free') and prov == 'openrouter':
            expanded = _openrouter_free_models()[:max_n]
        elif mid == 'auto':
            expanded = _discover_provider_models(prov, limit=max_n)[:max_n]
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
    """Extract and parse one JSON object from raw model output (stripping <think>, fences, trailing commas)."""
    cleaned = re.sub(r'<think>.*?</think>', '', raw or '', flags=re.S).strip()
    cleaned = re.sub(r'^```(?:json)?\s*|\s*```$', '', cleaned, flags=re.S).strip()
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    start = cleaned.find('{')
    end = cleaned.rfind('}')
    if start != -1 and end > start:
        snippet = re.sub(r',\s*([}\]])', r'\1', cleaned[start:end + 1])
        data = json.loads(snippet)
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
    timeout_sec: int = 120,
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
        'Accept': 'application/json',
        'User-Agent': 'marginofmath-open-llm',
    }
    if token != ANON_TOKEN:
        headers['Authorization'] = f'Bearer {token}'
    if provider == 'github':
        headers['X-GitHub-Api-Version'] = '2022-11-28'
    if provider == 'openrouter':
        headers['HTTP-Referer'] = 'https://github.com/viralengineyt/marginofmath'
        headers['X-Title'] = 'Margin of Math'

    body: dict[str, Any] = {
        'model': model,
        'messages': messages,
        'temperature': temperature,
        'max_tokens': MAX_TOKENS_BY_PROVIDER.get(provider, 3500),
    }
    if json_mode and provider != 'cloudflare':
        body['response_format'] = {'type': 'json_object'}
    if provider == 'groq' and model.startswith('openai/gpt-oss'):
        body['reasoning_effort'] = 'medium'
    elif provider == 'groq' and model.startswith('qwen/'):
        body['reasoning_format'] = 'hidden'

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
            if exc.code == 402 or any(m in lower_err for m in cap_markers):
                _exhausted_providers.add(provider)
                reason = 'billing/credits unavailable (HTTP 402)' if exc.code == 402 else 'daily allowance exhausted'
                print(f'[open-llm] {provider} {reason}; skipping for this run.', flush=True)
                break
            if exc.code == 400 and json_mode and 'response_format' in body:
                body.pop('response_format', None)
                continue
            if exc.code in (401, 402, 403, 404, 410, 413):
                if exc.code in (404, 410):
                    _retired_models.add((provider, model))
                break
            if exc.code == 429 and ('tokens per minute' in lower_err or 'rate limit' in lower_err):
                # Hand over immediately to the next model/provider rather than stalling.
                break
            retry_after = 0.0
            try:
                retry_after = float((exc.headers or {}).get('retry-after', '0') or 0)
            except (TypeError, ValueError):
                retry_after = 0.0
            if retry_after > 15:
                break
            if attempt == 0:
                sleep_fn(min(1.5, retry_after) if retry_after else 1.5)
        except json.JSONDecodeError as exc:
            raise OpenLLMError(f'{provider}/{model} returned non-JSON response: {exc}') from exc
        except (URLError, TimeoutError, OpenLLMError) as exc:
            last_err = OpenLLMError(f'{provider}/{model}: {type(exc).__name__}: {exc}')
            lower_msg = str(exc).lower()
            if 'empty message content' in lower_msg:
                _retired_models.add((provider, model))
            is_timeout = isinstance(exc, TimeoutError) or 'timed out' in lower_msg
            if is_timeout:
                _record_timeout(provider, model)
            if (
                is_timeout
                or 'empty http body' in lower_msg
                or 'empty message content' in lower_msg
            ):
                break
            if attempt == 0:
                sleep_fn(1.5)
    raise last_err or OpenLLMError(f'{provider}/{model} failed.')


def generate_open_text(
    *,
    prompt: str,
    model_spec: str,
    fallback_spec: str | None = None,
    system_instruction: str | None = None,
    response_json: bool = False,
    timeout_sec: int = 120,
    max_requests: int = 10,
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
    # Count only answered completions (not 404/410/429 transport failures), matching dataaimentor/guides.
    answered = 0
    for entry in entries:
        prov = entry['provider']
        mid = entry['model']
        if prov in _exhausted_providers or (prov, mid) in _retired_models or not _provider_token(prov):
            continue
        # Bypass low-TPM (8k TPM) models on long-form prompts to avoid rate-limit stalls.
        if (prov, mid) == ('groq', 'openai/gpt-oss-20b') and (
            len(prompt) > 3500 or 'longform' in prompt.lower() or 'long-form' in prompt.lower()
        ):
            continue

        messages: list[dict[str, str]] = []
        if sys_msg:
            messages.append({'role': 'system', 'content': sys_msg})
        messages.append({'role': 'user', 'content': prompt})

        for _attempt in range(1 + (repairs_per_model if response_json else 0)):
            if answered >= max_requests:
                raise OpenLLMError('Open-weight model budget reached: ' + ' | '.join(errors[-4:]))
            try:
                raw = _call_openai_chat(
                    prov,
                    mid,
                    messages,
                    json_mode=response_json,
                    timeout_sec=timeout_sec,
                    sleep_fn=sleep_fn,
                )
                answered += 1
                if response_json:
                    parse_json_object(raw)
                return raw
            except Exception as exc:
                errors.append(f'{prov}/{mid}: {exc}')
                print(f'[open-llm] {prov}/{mid} failed: {str(exc)[:220]}', flush=True)
                if isinstance(exc, OpenLLMError):
                    break
                messages = messages + [
                    {'role': 'assistant', 'content': raw[:6000]},
                    {'role': 'user', 'content': f'Invalid JSON ({exc}). Return one valid JSON object only.'},
                ]

    raise OpenLLMError('All open-weight providers failed: ' + ' | '.join(errors[-6:]))
