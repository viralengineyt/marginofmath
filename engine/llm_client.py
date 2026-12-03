import json
import os
import random
import time
from typing import Any


def _build_client(timeout_sec: int):
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Missing GEMINI_API_KEY environment variable.")
    from google import genai
    from google.genai import types
    http_options = types.HttpOptions(timeout=int(timeout_sec*1000))
    return genai.Client(api_key=api_key, http_options=http_options)


def _is_transient_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    transient_markers = [
        "429", "408", "500", "502", "503", "504",
        "resource_exhausted", "overloaded", "unavailable",
        "deadline", "timeout", "timed out", "connection",
    ]
    return any(marker in msg for marker in transient_markers)


def generate_text(
    prompt: str,
    model: str,
    thinking_level: str | None = None,
    timeout_sec: int = 60,
    fallback_model: str | None = None,
    fallback_thinking_level: str | None = None,
    system_instruction: str | None = None,
    response_json: bool = False,
    max_retries_per_model: int = 3,
) -> str:
    attempts_plan: list[tuple[str, str | None]] = [(model, thinking_level)]
    if fallback_model:
        attempts_plan.append((fallback_model, fallback_thinking_level))

    last_err: Exception | None = None
    for target_model, target_thinking in attempts_plan:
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
                if not _is_transient_error(exc) or attempt == max_retries_per_model:
                    break
                sleep_s = min(20.0, (2 ** attempt) + random.uniform(0.2, 1.5))
                time.sleep(sleep_s)

    raise RuntimeError(f"All Gemini attempts failed. Last error: {last_err}")


def generate_json(
    prompt: str,
    model: str,
    thinking_level: str | None = None,
    timeout_sec: int = 60,
    fallback_model: str | None = None,
    fallback_thinking_level: str | None = None,
    system_instruction: str | None = None,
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
    )
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        cleaned = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
    return json.loads(cleaned)
