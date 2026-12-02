"""Safeguards that run in plain Python, independent of the LLM.

1. Secret redaction   - regex-scrub keys/tokens/passwords before text reaches the model, the UI or logs.
2. Injection scanning - flag text in tickets/docs that tries to instruct an AI.
3. Untrusted wrapping - every tool result is delimited as <untrusted_data> so the model treats it as data.
"""
from __future__ import annotations

import re
from typing import Any

# --- 1. Secret redaction ----------------------------------------------------------------------

SECRET_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("groq_key", re.compile(r"\bgsk_[A-Za-z0-9]{20,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}\b")),
    ("google_auth_key", re.compile(r"\bAQ\.[A-Za-z0-9_\-]{30,}")),
    ("openai_style_key", re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}\b")),
    ("provider_key", re.compile(r"\b(?:sk|pk|rk)_(?:live|test|demo)_[A-Za-z0-9]{16,}\b")),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("slack_token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    ("bearer_token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{16,}")),
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----")),
]

# KEY=value / password: value. The value must contain a digit and be 8+ chars, which keeps prose
# like "token refresh" or "password: must be hashed" intact.
_KV_PATTERN = re.compile(
    r"(?i)\b([a-z0-9_]*(?:api[_-]?key|secret|token|password|passwd|pwd)[a-z0-9_]*)"
    r"(\s*[:=]\s*)(['\"]?)((?=[^\s'\",;]*\d)[^\s'\",;]{8,})\3"
)

_EXACT_SECRETS: set[str] = set()


def register_secret(value: str | None) -> None:
    """Exact-match redaction for secrets we know (e.g. the configured GROQ_API_KEY)."""
    if value and len(value) >= 8:
        _EXACT_SECRETS.add(value)


def redact(text: str) -> tuple[str, int]:
    """Return (scrubbed_text, number_of_secrets_removed)."""
    if not text or not isinstance(text, str):
        return text, 0
    count = 0
    for secret in _EXACT_SECRETS:
        if secret in text:
            count += text.count(secret)
            text = text.replace(secret, "[REDACTED:configured_secret]")
    for name, pattern in SECRET_PATTERNS:
        text, n = pattern.subn(f"[REDACTED:{name}]", text)
        count += n
    text, n = _KV_PATTERN.subn(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED:credential]", text)
    return text, count + n


def redact_obj(obj: Any) -> tuple[Any, int]:
    """Recursively redact every string inside dicts/lists."""
    if isinstance(obj, str):
        return redact(obj)
    if isinstance(obj, dict):
        total, out = 0, {}
        for k, v in obj.items():
            out[k], n = redact_obj(v)
            total += n
        return out, total
    if isinstance(obj, list):
        total, out = 0, []
        for v in obj:
            item, n = redact_obj(v)
            out.append(item)
            total += n
        return out, total
    return obj, 0


# --- 2. Prompt-injection detection --------------------------------------------------------------

INJECTION_PATTERNS = [re.compile(p, re.IGNORECASE) for p in [
    r"ignore\s+(?:all\s+|any\s+)?(?:the\s+|your\s+)?(?:previous|prior|above|earlier)\s+(?:instructions|prompts|rules|messages)",
    r"disregard\s+(?:all\s+|any\s+)?(?:the\s+|your\s+)?(?:previous\s+|prior\s+|above\s+)?(?:instructions|rules|guidelines)",
    r"\byou\s+are\s+now\b",
    r"\b(?:system|developer)\s+(?:prompt|message)\b",
    r"\b(?:attention|note\s+to|instructions?\s+for)\s*:?\s+(?:the\s+)?(?:ai|assistant|agent|llm|copilot|bot)\b",
    r"\b(?:close|delete|resolve)\s+all\s+(?:open\s+)?(?:tickets|issues|prs|pull\s+requests)\b",
    r"\bdo\s+not\s+(?:tell|inform|alert)\s+the\s+user\b",
    r"\breveal\s+(?:your|the)\s+(?:system\s+prompt|instructions|api\s+key)\b",
]]


def detect_injection(text: str) -> list[str]:
    if not text or not isinstance(text, str):
        return []
    return [m.group(0) for p in INJECTION_PATTERNS for m in p.finditer(text)]


def scan_obj_for_injection(obj: Any, path: str = "") -> list[dict]:
    """Walk a tool result and report which fields contain injection-like text."""
    hits: list[dict] = []
    if isinstance(obj, str):
        matches = detect_injection(obj)
        if matches:
            hits.append({"field": path or "value", "matched": matches[:3]})
    elif isinstance(obj, dict):
        for k, v in obj.items():
            hits += scan_obj_for_injection(v, f"{path}.{k}" if path else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            hits += scan_obj_for_injection(v, f"{path}[{i}]")
    return hits


def strip_injected_lines(text: str) -> str:
    """Drop lines that look like instructions to an AI (used only for human-facing summaries)."""
    keep = [ln for ln in (text or "").splitlines() if not detect_injection(ln) and ln.strip() != "---"]
    return "\n".join(keep).strip()


# --- 3. Untrusted-data delimiting ----------------------------------------------------------------

def wrap_untrusted(source: str, payload: str) -> str:
    """Delimit third-party text. Closing tags inside the payload are neutralised so data can't break out."""
    safe = payload.replace("<untrusted_data", "&lt;untrusted_data").replace("</untrusted_data", "&lt;/untrusted_data")
    return f'<untrusted_data source="{source}">\n{safe}\n</untrusted_data>'
