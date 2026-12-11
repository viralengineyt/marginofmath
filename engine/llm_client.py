from collections.abc import Sequence
import json
import os
import random
import time
from typing import Any

from engine.open_llm import ENDPOINTS as OPEN_ENDPOINTS, generate_open_text, parse_json_object

_TRANSIENT_HTTP_CODES = frozenset({408, 429, 500, 502, 503, 504})
_DEFAULT_MODEL_FALLBACKS: dict[str, tuple[str, str | None]] = {
    "gemini-3.8-flash": ("gemini-3.5-flash-lite", "low"),
    "gemini-3.5-flash-lite": ("gemini-3.8-flash", "low"),
}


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
    if any(k in cls_name for k in ("unavailable", "resourceexhausted", "toomanyrequests", "timeout", "connection")):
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


def _build_attempts_plan(
    model: str,
    thinking_level: str | None,
    fallback_model: str | Sequence[str] | None,
    fallback_thinking_level: str | None,
) -> list[tuple[str, str | None]]:
    plan: list[tuple[str, str | None]] = [(model, thinking_level)]
    seen_models: set[str] = {model}

    fallbacks: list[str] = []
    if isinstance(fallback_model, str) and fallback_model.strip():
        fallbacks.append(fallback_model.strip())
    elif isinstance(fallback_model, Sequence) and not isinstance(fallback_model, (str, bytes)):
        fallbacks.extend(str(m).strip() for m in fallback_model if str(m).strip())

    for fb in fallbacks:
        if fb not in seen_models:
            plan.append((fb, fallback_thinking_level))
            seen_models.add(fb)

    if model in _DEFAULT_MODEL_FALLBACKS:
        default_fb, default_think = _DEFAULT_MODEL_FALLBACKS[model]
        if default_fb not in seen_models:
            plan.append((default_fb, fallback_thinking_level or default_think))
            seen_models.add(default_fb)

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

    last_err: Exception | None = None
    for idx, (target_model, target_thinking) in enumerate(attempts_plan):
        for attempt in range(1, max_retries_per_model + 1):
            try:
                client = _build_client(timeout_sec=timeout_sec)
                config_kwargs: dict[str, Any] = {}
                if system_instruction:
                    config_kwargs["system_instruction"] = system_instruction
                if response_json:
                    config_kwargs["response_mime_type"] = "application/json"
                if target_thinking:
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
