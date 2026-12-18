"""Secure Gemini REST client with strict response validation and error mapping."""

from typing import Any

import httpx

from backend.config import ALLOWED_GEMINI_MODELS, Settings
from backend.knowledge import build_demo_reply, build_grounded_system_instruction
from backend.models import HistoryTurn


class GeminiClientError(Exception):
    """Structured error mapped to an HTTP status without leaking secrets."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def _extract_reply_text(payload: Any) -> str:
    if not isinstance(payload, dict):
        raise GeminiClientError(502, "AI provider returned an unexpected response payload.")

    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        prompt_feedback = payload.get("promptFeedback")
        if isinstance(prompt_feedback, dict) and prompt_feedback.get("blockReason"):
            raise GeminiClientError(
                400,
                "Your question could not be answered due to safety guidelines. Please rephrase.",
            )
        raise GeminiClientError(502, "AI provider returned no response candidates.")

    first = candidates[0]
    if not isinstance(first, dict):
        raise GeminiClientError(502, "AI provider returned a malformed candidate.")

    content = first.get("content")
    parts = content.get("parts") if isinstance(content, dict) else None
    if isinstance(parts, list):
        texts = [
            part["text"].strip()
            for part in parts
            if isinstance(part, dict) and isinstance(part.get("text"), str) and part["text"].strip()
        ]
        if texts:
            return " ".join(texts)

    finish_reason = first.get("finishReason", "")
    if finish_reason in {"SAFETY", "RECITATION", "PROHIBITED_CONTENT"}:
        raise GeminiClientError(
            400,
            "The response was filtered by AI safety policies. Please ask another admissions question.",
        )

    raise GeminiClientError(502, "AI provider response did not include readable text.")


def _sanitize_history(history: list[HistoryTurn], max_turns: int) -> list[dict[str, Any]]:
    max_messages = max(2, max_turns * 2)
    trimmed = history[-max_messages:]
    contents: list[dict[str, Any]] = []
    for turn in trimmed:
        if contents and contents[-1]["role"] == turn.role:
            # Merge adjacent same-role turns to keep Gemini alternation valid.
            contents[-1]["parts"][0]["text"] += f" {turn.text}"
        else:
            contents.append({"role": turn.role, "parts": [{"text": turn.text}]})

    while contents and contents[0]["role"] != "user":
        contents.pop(0)
    return contents


class GeminiClient:
    """Async client calling Gemini generateContent from server credentials."""

    def __init__(self, settings: Settings, http_client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self._external_client = http_client

    def resolve_model(self, requested_model: str | None) -> str:
        if requested_model and requested_model.strip():
            candidate = requested_model.strip()
            if candidate not in ALLOWED_GEMINI_MODELS:
                raise GeminiClientError(
                    400,
                    f"Unsupported model '{candidate}'. Allowed models: {', '.join(ALLOWED_GEMINI_MODELS)}",
                )
            return candidate
        return self.settings.resolved_default_model()

    async def generate_reply(
        self,
        *,
        message: str,
        history: list[HistoryTurn],
        custom_prompt: str | None = None,
        requested_model: str | None = None,
    ) -> tuple[str, str, bool]:
        """Return (reply_text, model_used, used_demo_mode)."""
        model = self.resolve_model(requested_model)
        api_key = self.settings.gemini_api_key.strip()

        if not api_key:
            if self.settings.demo_mode:
                return build_demo_reply(message), model, True
            raise GeminiClientError(
                503,
                "Gemini API is not configured on the server. Set GEMINI_API_KEY or enable DEMO_MODE=true.",
            )

        contents = _sanitize_history(history, self.settings.max_history_turns)
        if contents and contents[-1]["role"] == "user":
            contents[-1]["parts"][0]["text"] += f"\n{message}"
        else:
            contents.append({"role": "user", "parts": [{"text": message}]})

        url = f"{self.settings.gemini_api_base_url.rstrip('/')}/models/{model}:generateContent"
        body = {
            "system_instruction": {
                "parts": [{"text": build_grounded_system_instruction(custom_prompt)}]
            },
            "contents": contents,
            "generationConfig": {
                "maxOutputTokens": 220,
                "temperature": 0.5,
            },
        }
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        }

        try:
            if self._external_client is not None:
                response = await self._external_client.post(url, headers=headers, json=body)
            else:
                async with httpx.AsyncClient(
                    timeout=self.settings.gemini_timeout_seconds
                ) as client:
                    response = await client.post(url, headers=headers, json=body)
        except httpx.TimeoutException as exc:
            raise GeminiClientError(504, "AI provider request timed out. Please try again.") from exc
        except httpx.HTTPError as exc:
            raise GeminiClientError(502, "Unable to reach the AI provider. Check network connectivity.") from exc

        try:
            payload = response.json()
        except ValueError as exc:
            raise GeminiClientError(502, "AI provider returned invalid JSON.") from exc

        if response.status_code in (401, 403):
            raise GeminiClientError(
                502,
                "Upstream Gemini API credentials were rejected. Verify server GEMINI_API_KEY.",
            )
        if response.status_code == 429:
            raise GeminiClientError(
                429,
                "AI provider rate limit reached. Please wait a moment and try again.",
            )
        if response.status_code >= 400:
            upstream_msg = ""
            if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
                raw_msg = str(payload["error"].get("message", ""))
                # Never echo API key back if an upstream error includes query/header context.
                upstream_msg = raw_msg.replace(api_key, "[REDACTED]")
            detail = upstream_msg or f"Upstream AI error (HTTP {response.status_code})."
            raise GeminiClientError(502, detail)

        return _extract_reply_text(payload), model, False
