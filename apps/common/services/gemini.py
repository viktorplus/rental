"""The Gemini client: the only code of the project that sends data to a language model.

Only commands call it, and only with GEMINI_API_KEY set: an API request never waits for the model.
"""

import json
from typing import Any, Protocol

from django.conf import settings

from apps.common.constants import (
    AI_REQUEST_ATTEMPTS,
    AI_REQUEST_TIMEOUT_MS,
    AI_RETRY_BACKOFF,
    AI_RETRY_DELAY,
    DEFAULT_GEMINI_MODEL,
)

# A 429 RESOURCE_EXHAUSTED lists the broken limits (google.rpc.QuotaFailure, field quotaId), for example
# GenerateRequestsPerDayPerProjectPerModel-FreeTier - the free limit of requests per day and model.
DAILY_QUOTA_MARKER = "PerDay"


class GeminiError(Exception):
    """The model did not answer or answered outside the contract: the record is skipped, the run goes on."""


class GeminiQuotaExceeded(GeminiError):
    """The daily limit of the model is used up: the run stops, the other records wait for the next run."""


class JsonClient(Protocol):
    """What a service needs from a model: its name and a JSON text answer. A test passes its own."""

    model_name: str

    def generate_json(self, system_prompt: str, schema: dict[str, Any], payload: dict[str, Any]) -> str:
        """Send the request and return the text of the answer; raise GeminiError or GeminiQuotaExceeded."""
        ...


def is_daily_quota(exc: Exception) -> bool:
    """Tell whether a 429 left after the retries of the library is a daily limit (or an unknown one).

    A per-minute limit is False: only the record is skipped, the next one may pass.
    """
    if getattr(exc, "code", None) != 429:
        return False
    try:
        quota_ids = [violation.get("quotaId", "") for detail in exc.details["error"].get("details", [])
                     for violation in detail.get("violations", [])]
    except (AttributeError, KeyError, TypeError):
        # A body of another shape: which limit is used up is unknown, stopping is the safe side.
        return True
    return not quota_ids or any(DAILY_QUOTA_MARKER in quota_id for quota_id in quota_ids)


class GeminiClient:
    """Gemini over the google-genai library: a prompt, an answer schema and data go out, a JSON text comes back."""

    def __init__(self, api_key: str, model_name: str) -> None:
        # Imported here: the library takes seconds to load, and only the commands need it.
        from google import genai

        # The key goes only to the client of the library: not into attributes, logs or error messages.
        # The timeout is required: by default the library waits without a limit, and one hung connection would stop
        # the whole command. The library repeats a request after a temporary error by itself.
        self._client = genai.Client(api_key=api_key, http_options={
            "timeout": AI_REQUEST_TIMEOUT_MS,
            "retry_options": {"attempts": AI_REQUEST_ATTEMPTS, "initial_delay": AI_RETRY_DELAY,
                              "exp_base": AI_RETRY_BACKOFF},
        })
        self.model_name = model_name

    def generate_json(self, system_prompt: str, schema: dict[str, Any], payload: dict[str, Any]) -> str:
        """Send the data and return the JSON text of the answer; the schema binds the model, read_answer() checks it."""
        try:
            response = self._client.models.generate_content(
                model=self.model_name,
                contents=json.dumps(payload, ensure_ascii=False),
                config={"system_instruction": system_prompt, "response_mime_type": "application/json",
                        "response_json_schema": schema, "temperature": 0},
            )
        except Exception as exc:  # the border with an outside service: network, timeout, limit, key, unknown model
            # Only the class and the code go into the message: the text of a library error is not logged.
            reason = f"Gemini request failed: {type(exc).__name__} {getattr(exc, 'code', '')}".strip()
            raise (GeminiQuotaExceeded if is_daily_quota(exc) else GeminiError)(reason) from exc
        return response.text or ""


def gemini_client() -> GeminiClient | None:
    """Return the client with the key and the model of the settings, or None without GEMINI_API_KEY."""
    if not settings.GEMINI_API_KEY:
        return None
    return GeminiClient(settings.GEMINI_API_KEY, settings.GEMINI_MODEL or DEFAULT_GEMINI_MODEL)


def read_answer(text: str) -> dict[str, Any]:
    """Return the JSON object of an answer; anything else is GeminiError."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise GeminiError(f"answer is not JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise GeminiError("answer is not a JSON object")
    return data


def read_text(data: Any, key: str, max_length: int) -> str:
    """Return the text under the key of an answer object, cut to max_length; no object or no text is GeminiError."""
    text = data.get(key) if isinstance(data, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise GeminiError(f"{key} is not a non-empty string")
    return text.strip()[:max_length]
