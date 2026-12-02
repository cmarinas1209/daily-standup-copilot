"""Thin wrapper around the Groq chat-completions API (OpenAI-compatible tool calling).

If there is no API key, LLM_MODE=offline, or Groq errors twice, callers get LLMUnavailable and switch
to a deterministic fallback. That keeps the live demo working even if the network does not.
"""
from __future__ import annotations


class LLMUnavailable(Exception):
    pass


class LLMClient:
    def __init__(self, settings):
        self.settings = settings
        self.model = settings.groq_model
        self.enabled = settings.llm_mode == "groq"
        self._client = None
        if self.enabled:
            from groq import Groq
            self._client = Groq(api_key=settings.groq_api_key, timeout=30.0, max_retries=1)

    def chat(self, messages: list[dict], tools: list[dict] | None = None, json_mode: bool = False,
             temperature: float = 0.2, max_tokens: int = 1024):
        if not self.enabled:
            raise LLMUnavailable("offline mode (no GROQ_API_KEY or LLM_MODE=offline)")
        kwargs = {"model": self.model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        last_error: Exception | None = None
        for _ in range(2):  # one retry: Groq occasionally returns tool_use_failed for malformed calls
            try:
                return self._client.chat.completions.create(**kwargs).choices[0].message
            except Exception as exc:  # noqa: BLE001
                last_error = exc
        raise LLMUnavailable(f"Groq call failed: {type(last_error).__name__}: {str(last_error)[:200]}")
