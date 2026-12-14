from collections.abc import Sequence
import json
import os
import random
import threading
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from engine.open_llm import ENDPOINTS as OPEN_ENDPOINTS, generate_open_text, parse_json_object

_TRANSIENT_HTTP_CODES = frozenset({408, 429, 500, 502, 503, 504})

# High-IQ Multimodal Chain (Vision QA Filmstrip & Thumbnail Art Director — 20 RPM / 80 RPD combined free pool)
GEMINI_MULTIMODAL_CHAIN: tuple[str, ...] = (
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3-flash",
)
# High-Throughput Text & Critique Chain (Scripts, Research, Hook Scoring — 90 RPM combined free pool)
GEMINI_TEXT_CHAIN: tuple[str, ...] = (
    "gemma-4-31b-it",
    "gemma-4-26b-a4b-it",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
)
GEMINI_MIN_SPACING_SEC = 2.5

_SPACING_LOCK = threading.Lock()
_LAST_GEMINI_CALL_TS: float | None = None


def reset_gemini_pacing() -> None:
    """Reset in-process Gemini call spacing state (primarily for isolated unit tests)."""
    global _LAST_GEMINI_CALL_TS
    with _SPACING_LOCK:
        _LAST_GEMINI_CALL_TS = None


def _enforce_gemini_pacing(min_spacing_sec: float = GEMINI_MIN_SPACING_SEC) -> float:
    """Enforce >= 2.5s spacing with jitter between consecutive Gemini API calls in a run."""
    global _LAST_GEMINI_CALL_TS
    slept = 0.0
    now = time.monotonic()
    with _SPACING_LOCK:
        last_ts = _LAST_GEMINI_CALL_TS
        if last_ts is not None:
            elapsed = now - last_ts
            if elapsed < min_spacing_sec:
                jitter = random.uniform(0.05, 0.45)
                slept = (min_spacing_sec - elapsed) + jitter
        _LAST_GEMINI_CALL_TS = now + slept
    if slept > 0.0:
        time.sleep(slept)
    return slept


def _is_rate_limit_429(exc: Exception) -> bool:
    """Return True when exc is an HTTP 429 / quota / rate-limit error requiring immediate model rotation."""
    for attr in ("code", "status_code"):
        if getattr(exc, attr, None) == 429:
            return True
    resp = getattr(exc, "response", None)
    if resp is not None and getattr(resp, "status_code", None) == 429:
        return True
    cls_name = type(exc).__name__.lower()
    if "resourceexhausted" in cls_name or "toomanyrequests" in cls_name:
        return True
    msg = str(exc).lower()
    return any(m in msg for m in ("429", "resource_exhausted", "rate limit", "too many requests"))


def _build_client(timeout_sec: int):
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Missing GEMINI_API_KEY environment variable.")
    from google import genai
    from google.genai import types
    http_options = types.HttpOptions(timeout=int(timeout_sec * 1000))
    return genai.Client(api_key=api_key, http_options=http_options)


def _is_transient_error(exc: Exception) -> bool:
    for attr in ("code", "status_code"):
        val = getattr(exc, attr, None)
        if isinstance(val, int) and val in _TRANSIENT_HTTP_CODES:
            return True
    resp = getattr(exc, "response", None)
    if resp is not None:
        val = getattr(resp, "status_code", None)
        if isinstance(val, int) and val in _TRANSIENT_HTTP_CODES:
            return True

    cls_name = type(exc).__name__.lower()
    if any(k in cls_name for k in ("unavailable", "resourceexhausted", "toomanyrequests", "timeout", "connection", "servererror")):
        return True

    msg = str(exc).lower()
    transient_markers = (
        "429", "408", "500", "502", "503", "504",
        "resource_exhausted", "overloaded", "unavailable",
        "high demand", "try again", "rate limit", "quota",
        "service unavailable", "deadline", "timeout", "timed out",
        "connection", "empty response", "internal", "remotedisconnected",
        "server disconnected",
    )
    return any(marker in msg for marker in transient_markers)


def _openweights_config(model_override: str | None = None) -> tuple[str, str, str] | None:
    """Return (api_key, chat_completions_url, model) when OPENWEIGHTS_* env vars are configured."""
    api_key = os.environ.get("OPENWEIGHTS_API_KEY", "").strip()
    base_url = os.environ.get("OPENWEIGHTS_BASE_URL", "").strip()
    model = (model_override or os.environ.get("OPENWEIGHTS_MODEL", "")).strip()
    if not (api_key and base_url and model):
        return None
    endpoint = base_url.rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint = f"{endpoint}/chat/completions"
    return api_key, endpoint, model


def _is_openweights_explicit(model: str) -> bool:
    s = (model or "").strip().lower()
    return s == "openweights" or s.startswith("openweights:")


def _call_openweights(
    *,
    prompt: str,
    api_key: str,
    endpoint: str,
    model_name: str,
    system_instruction: str | None = None,
    response_json: bool = False,
    timeout_sec: int = 60,
    max_retries: int = 2,
) -> str:
    """Call an OpenAI-compatible open-weights chat completions endpoint with strict JSON repair."""
    sys_msg = (system_instruction or "").strip()
    if response_json:
        json_rule = "Reply with one valid JSON object only. No markdown fences, no commentary."
        sys_msg = f"{sys_msg}\n{json_rule}".strip() if sys_msg else json_rule

    messages: list[dict[str, str]] = []
    if sys_msg:
        messages.append({"role": "system", "content": sys_msg})
    messages.append({"role": "user", "content": prompt})

    use_response_format = response_json
    last_err: Exception | None = None

    for repair_try in range(2 if response_json else 1):
        body: dict[str, Any] = {
            "model": model_name,
            "messages": messages,
            "temperature": 0.4 if response_json else 0.6,
        }
        if use_response_format:
            body["response_format"] = {"type": "json_object"}

        raw_content = ""
        for attempt in range(1, max_retries + 1):
            req = Request(
                endpoint,
                data=json.dumps(body).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": "marginofmath-openweights-fallback",
                },
                method="POST",
            )
            try:
                with urlopen(req, timeout=timeout_sec) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                choices = payload.get("choices") or []
                if not choices:
                    raise RuntimeError(f"Open-weights {model_name} returned empty choices.")
                content = (choices[0].get("message") or {}).get("content")
                if isinstance(content, list):
                    content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
                if not content or not str(content).strip():
                    raise RuntimeError(f"Open-weights {model_name} returned empty content.")
                raw_content = str(content).strip()
                break
            except HTTPError as exc:
                raw_err = exc.read().decode("utf-8", errors="replace") if hasattr(exc, "read") else str(exc)
                if exc.code == 400 and use_response_format:
                    use_response_format = False
                    body.pop("response_format", None)
                    continue
                last_err = RuntimeError(f"Open-weights {model_name} HTTP {exc.code}: {raw_err[:240]}")
                if exc.code in _TRANSIENT_HTTP_CODES and attempt < max_retries:
                    time.sleep(_retry_sleep_seconds(attempt))
                    continue
                raise last_err from exc
            except (URLError, TimeoutError, json.JSONDecodeError, RuntimeError) as exc:
                last_err = exc
                if attempt < max_retries and (_is_transient_error(exc) or isinstance(exc, (URLError, TimeoutError))):
                    time.sleep(_retry_sleep_seconds(attempt))
                    continue
                raise RuntimeError(f"Open-weights {model_name} failed: {exc}") from exc

        if not response_json:
            return raw_content
        try:
            parse_json_object(raw_content)
            return raw_content
        except json.JSONDecodeError as exc:
            last_err = exc
            if repair_try == 0:
                messages = messages + [
                    {"role": "assistant", "content": raw_content[:6000]},
                    {"role": "user", "content": f"Invalid JSON ({exc}). Return one valid JSON object only."},
                ]
                continue
            raise

    raise RuntimeError(f"Open-weights fallback failed: {last_err}")


def _resolve_chain_models(model: str) -> tuple[str, list[str]]:
    raw = (model or "").strip()
    low = raw.lower()
    if low in ("gemini:multimodal", "gemini:vision"):
        return GEMINI_MULTIMODAL_CHAIN[0], list(GEMINI_MULTIMODAL_CHAIN[1:])
    if low in ("gemini:text", "gemini:critique", "gemini:fast"):
        return GEMINI_TEXT_CHAIN[0], list(GEMINI_TEXT_CHAIN[1:])
    if raw in GEMINI_MULTIMODAL_CHAIN:
        idx = GEMINI_MULTIMODAL_CHAIN.index(raw)
        return raw, list(GEMINI_MULTIMODAL_CHAIN[idx + 1 :])
    if raw in GEMINI_TEXT_CHAIN:
        idx = GEMINI_TEXT_CHAIN.index(raw)
        return raw, list(GEMINI_TEXT_CHAIN[idx + 1 :])
    return raw, []


def _build_attempts_plan(
    model: str,
    thinking_level: str | None,
    fallback_model: str | Sequence[str] | None,
    fallback_thinking_level: str | None,
) -> list[tuple[str, str | None]]:
    primary_model, chain_tail = _resolve_chain_models(model)
    plan: list[tuple[str, str | None]] = [(primary_model, thinking_level)]
    seen_models: set[str] = {primary_model}

    fallbacks: list[str] = []
    if isinstance(fallback_model, str) and fallback_model.strip():
        fallbacks.append(fallback_model.strip())
    elif isinstance(fallback_model, Sequence) and not isinstance(fallback_model, (str, bytes)):
        fallbacks.extend(str(m).strip() for m in fallback_model if str(m).strip())

    for fb in fallbacks:
        fb_primary, _ = _resolve_chain_models(fb)
        if fb_primary not in seen_models:
            plan.append((fb_primary, fallback_thinking_level))
            seen_models.add(fb_primary)

    for chain_fb in chain_tail:
        if chain_fb not in seen_models:
            plan.append((chain_fb, fallback_thinking_level or thinking_level))
            seen_models.add(chain_fb)

    return plan


def _retry_sleep_seconds(attempt: int, base_backoff_sec: float = 2.0, max_backoff_sec: float = 24.0) -> float:
    exp_delay = base_backoff_sec * (2 ** max(0, attempt - 1))
    jitter = random.uniform(0.25, 1.75)
    return min(max_backoff_sec, exp_delay + jitter)


def _is_open_spec(model: str) -> bool:
    s = (model or '').strip()
    if s.startswith('open:'):
        return True
    if ':' in s:
        return s.split(':', 1)[0] in OPEN_ENDPOINTS
    return False


def generate_text(
    prompt: str,
    model: str,
    thinking_level: str | None = None,
    timeout_sec: int = 60,
    fallback_model: str | Sequence[str] | None = None,
    fallback_thinking_level: str | None = None,
    system_instruction: str | None = None,
    response_json: bool = False,
    max_retries_per_model: int = 3,
) -> str:
    if _is_openweights_explicit(model):
        override = model.split(":", 1)[1].strip() if ":" in model else None
        ow_cfg = _openweights_config(model_override=override)
        if ow_cfg is None:
            raise RuntimeError(
                "Missing OPENWEIGHTS_API_KEY, OPENWEIGHTS_BASE_URL, or OPENWEIGHTS_MODEL for open-weights provider."
            )
        api_key, endpoint, ow_model = ow_cfg
        return _call_openweights(
            prompt=prompt,
            api_key=api_key,
            endpoint=endpoint,
            model_name=ow_model,
            system_instruction=system_instruction,
            response_json=response_json,
            timeout_sec=timeout_sec,
        )

    if _is_open_spec(model):
        fb = fallback_model[0] if isinstance(fallback_model, (list, tuple)) and fallback_model else fallback_model
        return generate_open_text(
            prompt=prompt,
            model_spec=model,
            fallback_spec=fb if isinstance(fb, str) else None,
            system_instruction=system_instruction,
            response_json=response_json,
            timeout_sec=timeout_sec,
        )

    attempts_plan = _build_attempts_plan(model, thinking_level, fallback_model, fallback_thinking_level)
    _enforce_gemini_pacing()

    last_err: Exception | None = None
    for idx, (target_model, target_thinking) in enumerate(attempts_plan):
        if _is_openweights_explicit(target_model):
            override = target_model.split(":", 1)[1].strip() if ":" in target_model else None
            ow_cfg = _openweights_config(model_override=override)
            if ow_cfg is not None:
                api_key, endpoint, ow_model = ow_cfg
                return _call_openweights(
                    prompt=prompt,
                    api_key=api_key,
                    endpoint=endpoint,
                    model_name=ow_model,
                    system_instruction=system_instruction,
                    response_json=response_json,
                    timeout_sec=timeout_sec,
                )
            continue
        if _is_open_spec(target_model):
            return generate_open_text(
                prompt=prompt,
                model_spec=target_model,
                system_instruction=system_instruction,
                response_json=response_json,
                timeout_sec=timeout_sec,
            )

        for attempt in range(1, max_retries_per_model + 1):
            try:
                client = _build_client(timeout_sec=timeout_sec)
                config_kwargs: dict[str, Any] = {}
                if system_instruction:
                    config_kwargs["system_instruction"] = system_instruction
                if response_json and not target_model.startswith("gemma-"):
                    config_kwargs["response_mime_type"] = "application/json"
                if target_thinking and not target_model.startswith("gemma-"):
                    from google.genai import types
                    normalized = target_thinking.upper()
                    if target_model.startswith("gemini-4") and normalized == "MINIMAL":
                        normalized = "LOW"
                    config_kwargs["thinking_config"] = types.ThinkingConfig(
                        thinking_level=normalized
                    )
                if config_kwargs:
                    from google.genai import types
                    cfg = types.GenerateContentConfig(**config_kwargs)
                else:
                    cfg = None
                with client as active_client:
                    resp = active_client.models.generate_content(
                        model=target_model,
                        contents=prompt,
                        config=cfg,
                    )
                if resp and resp.text:
                    return resp.text.strip()
                raise RuntimeError("Empty response text from Gemini.")
            except Exception as exc:
                last_err = exc
                if _is_rate_limit_429(exc):
                    if idx + 1 < len(attempts_plan):
                        next_model = attempts_plan[idx + 1][0]
                        print(
                            f"Gemini {target_model} hit HTTP 429; immediately rotating to {next_model}.",
                            flush=True,
                        )
                    break
                transient = _is_transient_error(exc)
                if not transient:
                    break
                if attempt < max_retries_per_model:
                    sleep_s = _retry_sleep_seconds(attempt)
                    print(
                        f"Gemini {target_model} transient error ({attempt}/{max_retries_per_model}): "
                        f"{type(exc).__name__}; retrying in {sleep_s:.2f}s.",
                        flush=True,
                    )
                    time.sleep(sleep_s)
                    continue
                if idx + 1 < len(attempts_plan):
                    next_model = attempts_plan[idx + 1][0]
                    print(
                        f"Gemini {target_model} exhausted {max_retries_per_model} transient attempts; "
                        f"falling back to {next_model}.",
                        flush=True,
                    )
                    break

    ow_cfg = _openweights_config()
    if ow_cfg is not None:
        api_key, endpoint, ow_model = ow_cfg
        print(
            f"All Gemini attempts exhausted ({type(last_err).__name__ if last_err else 'error'}); "
            f"falling back to open-weights model {ow_model}.",
            flush=True,
        )
        return _call_openweights(
            prompt=prompt,
            api_key=api_key,
            endpoint=endpoint,
            model_name=ow_model,
            system_instruction=system_instruction,
            response_json=response_json,
            timeout_sec=timeout_sec,
        )

    raise RuntimeError(f"All Gemini attempts failed. Last error: {last_err}")


def generate_json(
    prompt: str,
    model: str,
    thinking_level: str | None = None,
    timeout_sec: int = 60,
    fallback_model: str | Sequence[str] | None = None,
    fallback_thinking_level: str | None = None,
    system_instruction: str | None = None,
    max_retries_per_model: int = 3,
) -> dict[str, Any]:
    raw = generate_text(
        prompt=prompt,
        model=model,
        thinking_level=thinking_level,
        timeout_sec=timeout_sec,
        fallback_model=fallback_model,
        fallback_thinking_level=fallback_thinking_level,
        system_instruction=system_instruction,
        response_json=True,
        max_retries_per_model=max_retries_per_model,
    )
    return parse_json_object(raw)


def generate_vision_json(
    prompt: str,
    image_paths: str | os.PathLike[str] | Sequence[str | os.PathLike[str]],
    model: str = GEMINI_MULTIMODAL_CHAIN[0],
    thinking_level: str | None = "low",
    timeout_sec: int = 75,
    fallback_model: str | Sequence[str] | None = GEMINI_MULTIMODAL_CHAIN[1:],
    system_instruction: str | None = None,
    max_retries_per_model: int = 2,
) -> dict[str, Any]:
    """Call Gemini Multimodal Vision with 2.5s pacing and immediate 429 rotation across the multimodal chain."""
    from pathlib import Path
    from google.genai import types

    paths = [Path(image_paths)] if isinstance(image_paths, (str, os.PathLike)) else [Path(p) for p in image_paths]
    parts: list[Any] = [prompt]
    part_cls = getattr(types, "Part", None)
    for p in paths:
        mime = "image/jpeg" if p.suffix.lower() in (".jpg", ".jpeg") else "image/png"
        if part_cls is not None and hasattr(part_cls, "from_bytes"):
            parts.append(part_cls.from_bytes(data=p.read_bytes(), mime_type=mime))
        else:
            parts.append({"mime_type": mime, "data": p.read_bytes()})

    primary_model, chain_tail = _resolve_chain_models(model)
    plan: list[tuple[str, str | None]] = [(primary_model, thinking_level)]
    seen: set[str] = {primary_model}
    fb_list = [fallback_model] if isinstance(fallback_model, str) else list(fallback_model or ())
    for fb in [*fb_list, *chain_tail]:
        fb_m, _ = _resolve_chain_models(fb)
        if fb_m and fb_m not in seen and not _is_open_spec(fb_m) and not _is_openweights_explicit(fb_m):
            plan.append((fb_m, thinking_level))
            seen.add(fb_m)

    _enforce_gemini_pacing()
    last_err: Exception | None = None
    for idx, (target_model, target_thinking) in enumerate(plan):
        for attempt in range(1, max_retries_per_model + 1):
            try:
                client = _build_client(timeout_sec=timeout_sec)
                cfg_kwargs: dict[str, Any] = {}
                if not target_model.startswith("gemma-"):
                    cfg_kwargs["response_mime_type"] = "application/json"
                if system_instruction:
                    cfg_kwargs["system_instruction"] = system_instruction
                if target_thinking and not target_model.startswith("gemma-"):
                    normalized = target_thinking.upper()
                    if target_model.startswith("gemini-4") and normalized == "MINIMAL":
                        normalized = "LOW"
                    cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=normalized)
                cfg = types.GenerateContentConfig(**cfg_kwargs) if cfg_kwargs else None
                with client as active_client:
                    resp = active_client.models.generate_content(
                        model=target_model,
                        contents=parts,
                        config=cfg,
                    )
                if resp and resp.text:
                    return parse_json_object(resp.text.strip())
                raise RuntimeError("Empty multimodal response text from Gemini.")
            except Exception as exc:
                last_err = exc
                if _is_rate_limit_429(exc):
                    if idx + 1 < len(plan):
                        print(
                            f"Gemini Vision {target_model} hit HTTP 429; immediately rotating to {plan[idx + 1][0]}.",
                            flush=True,
                        )
                    break
                if _is_transient_error(exc) and attempt < max_retries_per_model:
                    time.sleep(_retry_sleep_seconds(attempt))
                    continue
                break
    raise RuntimeError(f"Gemini Vision JSON failed: {last_err}")
