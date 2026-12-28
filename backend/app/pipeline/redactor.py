import math
import re
from collections import Counter
from dataclasses import dataclass

REDACTED_API_KEY = "[REDACTED_API_KEY]"
REDACTED_JWT = "[REDACTED_JWT]"
REDACTED_EMAIL = "[REDACTED_EMAIL]"
REDACTED_PHONE = "[REDACTED_PHONE]"
REDACTED_CARD = "[REDACTED_CARD]"

_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{10,}\b")
_API_KEY_RE = re.compile(
    r"\b(?:"
    r"sk-ant-[A-Za-z0-9_-]{20,}"
    r"|sk-or-v1-[0-9a-f]{64}"
    r"|sk-[A-Za-z0-9_-]{20,}"
    r"|AIza[0-9A-Za-z_-]{35}"
    r"|gsk_[A-Za-z0-9]{40,}"
    r"|bf_live_[0-9a-fA-F]{8}_[0-9a-fA-F]{32}"
    r"|bf_live_[A-Za-z0-9_]{16,}"
    r"|(?:AKIA|ASIA)[0-9A-Z]{16}"
    r")\b"
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_CARD_CANDIDATE_RE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_PHONE_RE = re.compile(
    r"(?<!\w)(?:"
    r"\+[1-9]\d{9,14}"
    r"|(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)[\s.-]?|\d{3}[\s.-])\d{3}[\s.-]\d{4}"
    r"|\+\d{1,3}[\s.-]?\d{5}[\s.-]\d{5}"
    r")(?!\w)"
)
_SECRET_ASSIGN_RE = re.compile(
    r"(?i)\b(?:api[_-]?key|secret[_-]?key|aws_secret_access_key|access[_-]?token|"
    r"auth[_-]?token|client[_-]?secret)"
    r"[\"']?\s*[:=]\s*[\"']?([A-Za-z0-9/+=_-]{20,})[\"']?"
)
_HIGH_ENTROPY_RE = re.compile(
    r"\b(?=[A-Za-z0-9/+=_-]{32,}\b)"
    r"(?=[A-Za-z0-9/+=_-]*[a-z])"
    r"(?=[A-Za-z0-9/+=_-]*[A-Z])"
    r"(?=[A-Za-z0-9/+=_-]*\d)"
    r"[A-Za-z0-9/+=_-]{32,}\b"
)
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


@dataclass(frozen=True)
class RedactionResult:
    redacted_text: str
    count: int
    tags: list[str]


def _shannon_entropy(value: str) -> float:
    if not value:
        return 0.0
    length = len(value)
    counts = Counter(value)
    return -sum((freq / length) * math.log2(freq / length) for freq in counts.values())


def _luhn_valid(digits: str) -> bool:
    if not (13 <= len(digits) <= 19) or not digits.isdigit():
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        num = ord(ch) - 48
        if idx % 2 == 1:
            num *= 2
            if num > 9:
                num -= 9
        total += num
    return total % 10 == 0


def redact_text(text: str) -> RedactionResult:
    """Scrub API keys, JWTs, emails, phone numbers, and Luhn-valid cards from text."""
    if not text:
        return RedactionResult(redacted_text=text, count=0, tags=[])

    count = 0
    tags: list[str] = []

    def _record(tag: str) -> None:
        nonlocal count
        count += 1
        if tag not in tags:
            tags.append(tag)

    def _sub_fixed(pattern: re.Pattern[str], placeholder: str, tag: str, value: str) -> str:
        def _repl(_match: re.Match[str]) -> str:
            _record(tag)
            return placeholder

        return pattern.sub(_repl, value)

    def _sub_card(match: re.Match[str]) -> str:
        raw = match.group(0)
        digits = raw.replace(" ", "").replace("-", "")
        if _luhn_valid(digits):
            _record("CARD")
            return REDACTED_CARD
        return raw

    def _sub_secret_assign(match: re.Match[str]) -> str:
        secret = match.group(1)
        if _shannon_entropy(secret) >= 3.5:
            _record("API_KEY")
            start, end = match.span(1)
            base = match.start(0)
            full = match.group(0)
            return f"{full[: start - base]}{REDACTED_API_KEY}{full[end - base :]}"
        return match.group(0)

    def _sub_high_entropy(match: re.Match[str]) -> str:
        token = match.group(0)
        if _UUID_RE.match(token) or "REDACTED_" in token:
            return token
        if _shannon_entropy(token) >= 4.2:
            _record("API_KEY")
            return REDACTED_API_KEY
        return token

    # Run higher-specificity patterns first so cards/phones never mangle JWTs or API keys.
    result = _sub_fixed(_JWT_RE, REDACTED_JWT, "JWT", text)
    result = _sub_fixed(_API_KEY_RE, REDACTED_API_KEY, "API_KEY", result)
    result = _sub_fixed(_EMAIL_RE, REDACTED_EMAIL, "EMAIL", result)
    result = _CARD_CANDIDATE_RE.sub(_sub_card, result)
    result = _sub_fixed(_PHONE_RE, REDACTED_PHONE, "PHONE", result)
    result = _SECRET_ASSIGN_RE.sub(_sub_secret_assign, result)
    result = _HIGH_ENTROPY_RE.sub(_sub_high_entropy, result)

    return RedactionResult(redacted_text=result, count=count, tags=tags)
