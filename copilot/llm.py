"""Thin wrapper around an OpenAI-compatible chat-completions API with tool calling.

Providers:
- gemini: Google Gemini via its OpenAI-compatible endpoint (uses the `openai` package)
- groq:   Groq (uses the `groq` package)

If there is no API key, LLM_MODE=offline, or the provider errors twice, callers get LLMUnavailable and
switch to a deterministic fallback. That keeps the live demo working even if the network does not.
"""
from __future__ import annotations

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


class LLMUnavailable(Exception):
    pass


class LLMClient:
    def __init__(self, settings):
        self.settings = settings
        self.provider = settings.llm_mode
        self.model = settings.llm_model
        self.enabled = self.provider in {"gemini", "groq"}
        self._client = None
        if self.provider == "gemini":
            from openai import OpenAI
            self._client = OpenAI(api_key=settings.gemini_api_key, base_url=GEMINI_BASE_URL,
                                  timeout=30.0, max_retries=1)
        elif self.provider == "groq":
            from groq import Groq
            self._client = Groq(api_key=settings.groq_api_key, timeout=30.0, max_retries=1)

    def chat(self, messages: list[dict], tools: list[dict] | None = None, json_mode: bool = False,
             temperature: float = 0.2, max_tokens: int = 1024):
        if not self.enabled:
            raise LLMUnavailable("offline mode (no GEMINI_API_KEY/GROQ_API_KEY or LLM_MODE=offline)")
        kwargs = {"model": self.model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
        if self.provider == "gemini":
            # Gemini "thinking" tokens count against max_tokens; keep reasoning light so answers aren't cut off.
            kwargs["reasoning_effort"] = "low"
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        last_error: Exception | None = None
        for _ in range(2):  # one retry: providers occasionally return malformed tool calls
            try:
                return self._client.chat.completions.create(**kwargs).choices[0].message
            except Exception as exc:  # noqa: BLE001
                last_error = exc
        raise LLMUnavailable(f"{self.provider} call failed: {type(last_error).__name__}: {str(last_error)[:200]}")
