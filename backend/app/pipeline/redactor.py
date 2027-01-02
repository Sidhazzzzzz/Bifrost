import math
import re
from collections import Counter
from dataclasses import dataclass

REDACTED_API_KEY = "[REDACTED_API_KEY]"
REDACTED_JWT = "[REDACTED_JWT]"
REDACTED_EMAIL = "[REDACTED_EMAIL]"
REDACTED_PHONE = "[REDACTED_PHONE]"
REDACTED_CARD = "[REDACTED_CARD]"
REDACTED_PASSWORD = "[REDACTED_PASSWORD]"
REDACTED_PRIVATE_KEY = "[REDACTED_PRIVATE_KEY]"

MAX_ENTROPY_TOKEN_LEN = 256

_PEM_BEGIN_RE = re.compile(r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY-----")
_PEM_END_RE = re.compile(r"-----END [A-Z0-9 ]{0,40}PRIVATE KEY-----")
_JWT_RE = re.compile(
    r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"
)
_API_KEY_RE = re.compile(
    r"\b(?:"
    r"sk-ant-[A-Za-z0-9_-]{20,256}"
    r"|sk-or-v1-[0-9a-f]{64}"
    r"|sk-[A-Za-z0-9_-]{20,256}"
    r"|(?:sk|rk)_live_[A-Za-z0-9]{10,256}"
    r"|xox[baprs]-[A-Za-z0-9-]{10,256}"
    r"|AIza[0-9A-Za-z_-]{35}"
    r"|gsk_[A-Za-z0-9]{40,256}"
    r"|ghp_[A-Za-z0-9]{36}"
    r"|github_pat_[A-Za-z0-9_]{20,256}"
    r"|bf_live_[0-9a-fA-F]{8}_[0-9a-fA-F]{32}"
    r"|bf_live_[A-Za-z0-9_]{16,256}"
    r"|(?:AKIA|ASIA)[0-9A-Z]{16}"
    r")\b"
)
_URL_USERINFO_RE = re.compile(r"(https?://[^/\s:@]+:)([^/\s@]+)(@)")
_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@"
    r"[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,24}(?![A-Za-z0-9-]|\.[A-Za-z0-9])"
)
_CARD_CANDIDATE_RE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_PHONE_RE = re.compile(
    r"(?<!\w)(?:"
    r"\+91[\s.-]?[6-9]\d{9}"
    r"|\+[1-9]\d{9,14}"
    r"|(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)[\s.-]?|\d{3}[\s.-])\d{3}[\s.-]\d{4}"
    r"|\+\d{1,3}[\s.-]?\d{5}[\s.-]\d{5}"
    r")(?!\w)"
)
_INDIAN_CONTEXT_PHONE_RE = re.compile(
    r"(?i)(?:phone|mobile|cell|tel|contact|call|whatsapp|number|reach)\b"
    r"[^0-9\n]{0,24}(?<!\d)([6-9]\d{9})(?!\d)"
)
_SECRET_ASSIGN_RE = re.compile(
    r"(?i)\b(?:api[_-]?key|secret[_-]?key|aws_secret_access_key|access[_-]?token|"
    r"auth[_-]?token|client[_-]?secret)"
    r"[\"']?\s*[:=]\s*[\"']?([A-Za-z0-9/+=_-]{20,256})[\"']?"
)
_PASSWORD_ASSIGN_RE = re.compile(
    r"""(?i)\b(?:[a-z0-9_]*password|passwd|pwd)["']?\s*(?:=(?!=)|:)\s*"""
    r"""(?:"([^"\n]{1,256})"|'([^'\n]{1,256})')"""
)
_UNQUOTED_PASSWORD_RE = re.compile(
    r"""(?i)\b(?:[a-z0-9_]*password|passwd|pwd)=(?!=)"""
    r"""(?!os\.|process\.|request\.|\$|getenv|None\b|null\b|undefined\b|true\b|false\b)"""
    r"""([^\s,;#"')\]\}]{6,256})"""
)
_ENV_PASSWORD_RE = re.compile(
    r"""(?m)^[ \t]*(?:export[ \t]+)?[A-Z0-9_]*PASSWORD="""
    r"""(?!os\.|process\.|\$|getenv)([^\s#()"']{1,256})[ \t]*$"""
)
# Linear-time token scanner (excludes '/' so POSIX/URL paths are never matched or mangled).
_HIGH_ENTROPY_TOKEN_RE = re.compile(r"[A-Za-z0-9+=_-]+")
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
    """Scrub API keys, PEM keys, passwords, JWTs, emails, phones, and cards in linear time."""
    if not text:
        return RedactionResult(redacted_text=text, count=0, tags=[])

    count = 0
    tags: list[str] = []

    def _record(tag: str) -> None:
        nonlocal count
        count += 1
        if tag not in tags:
            tags.append(tag)

    def _sub_pem(source: str) -> str:
        if "-----BEGIN " not in source:
            return source
        parts: list[str] = []
        pos = 0
        for begin in _PEM_BEGIN_RE.finditer(source):
            start, begin_end = begin.span()
            if start < pos:
                continue
            parts.append(source[pos:start])
            window_end = min(len(source), begin_end + 8192)
            next_begin = _PEM_BEGIN_RE.search(source, begin_end, window_end)
            search_end = next_begin.start() if next_begin is not None else window_end
            end_match = _PEM_END_RE.search(source, begin_end, search_end)
            pos = end_match.end() if end_match is not None else begin_end
            _record("PRIVATE_KEY")
            parts.append(REDACTED_PRIVATE_KEY)
        if pos == 0:
            return source
        parts.append(source[pos:])
        return "".join(parts)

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
        # Skip benign snake_case / SCREAMING_SNAKE_CASE identifiers and placeholders.
        has_digit = any("0" <= ch <= "9" for ch in secret)
        has_mixed = (
            any("a" <= ch <= "z" for ch in secret)
            and any("A" <= ch <= "Z" for ch in secret)
        )
        has_b64_sym = "/" in secret or "+" in secret
        if not (has_digit or has_mixed or has_b64_sym):
            return match.group(0)
        if _shannon_entropy(secret) >= 3.5:
            _record("API_KEY")
            start, end = match.span(1)
            base = match.start(0)
            full = match.group(0)
            return f"{full[: start - base]}{REDACTED_API_KEY}{full[end - base :]}"
        return match.group(0)

    def _sub_password_assign(match: re.Match[str]) -> str:
        group_idx = 1 if match.group(1) is not None else 2
        secret = match.group(group_idx)
        if "REDACTED_" in secret:
            return match.group(0)
        _record("PASSWORD")
        start, end = match.span(group_idx)
        base = match.start(0)
        full = match.group(0)
        return f"{full[: start - base]}{REDACTED_PASSWORD}{full[end - base :]}"

    def _sub_env_password(match: re.Match[str]) -> str:
        secret = match.group(1)
        if "REDACTED_" in secret:
            return match.group(0)
        _record("PASSWORD")
        start, end = match.span(1)
        base = match.start(0)
        full = match.group(0)
        return f"{full[: start - base]}{REDACTED_PASSWORD}{full[end - base :]}"

    def _sub_group1(
        pattern: re.Pattern[str], placeholder: str, tag: str, source: str
    ) -> str:
        def _repl(match: re.Match[str]) -> str:
            secret = match.group(1)
            if "REDACTED_" in secret:
                return match.group(0)
            _record(tag)
            start, end = match.span(1)
            base = match.start(0)
            full = match.group(0)
            return f"{full[: start - base]}{placeholder}{full[end - base :]}"

        return pattern.sub(_repl, source)

    def _sub_url_userinfo(match: re.Match[str]) -> str:
        if "REDACTED_" in match.group(2):
            return match.group(0)
        _record("PASSWORD")
        return f"{match.group(1)}{REDACTED_PASSWORD}{match.group(3)}"

    def _sub_high_entropy(source: str) -> str:
        def _repl(match: re.Match[str]) -> str:
            token = match.group(0)
            tok_len = len(token)
            if tok_len < 32 or tok_len > MAX_ENTROPY_TOKEN_LEN:
                return token
            start, end = match.span(0)
            # Never redact segments sitting directly inside a POSIX or URL path.
            if (start > 0 and source[start - 1] == "/") or (
                end < len(source) and source[end] == "/"
            ):
                return token
            if _UUID_RE.match(token) or "REDACTED_" in token:
                return token
            has_lower = any("a" <= ch <= "z" for ch in token)
            has_upper = any("A" <= ch <= "Z" for ch in token)
            has_digit = any("0" <= ch <= "9" for ch in token)
            if not (has_lower and has_upper and has_digit):
                return token
            if _shannon_entropy(token) >= 4.2:
                _record("API_KEY")
                return REDACTED_API_KEY
            return token

        return _HIGH_ENTROPY_TOKEN_RE.sub(_repl, source)

    # Run higher-specificity patterns first so cards/phones never mangle keys or JWTs.
    result = _sub_pem(text)
    result = _sub_fixed(_JWT_RE, REDACTED_JWT, "JWT", result)
    result = _sub_fixed(_API_KEY_RE, REDACTED_API_KEY, "API_KEY", result)
    if "://" in result and "@" in result:
        result = _URL_USERINFO_RE.sub(_sub_url_userinfo, result)
    if "@" in result:
        result = _sub_fixed(_EMAIL_RE, REDACTED_EMAIL, "EMAIL", result)
    result = _CARD_CANDIDATE_RE.sub(_sub_card, result)
    result = _sub_fixed(_PHONE_RE, REDACTED_PHONE, "PHONE", result)
    result = _sub_group1(_INDIAN_CONTEXT_PHONE_RE, REDACTED_PHONE, "PHONE", result)
    result = _SECRET_ASSIGN_RE.sub(_sub_secret_assign, result)
    result = _PASSWORD_ASSIGN_RE.sub(_sub_password_assign, result)
    result = _sub_group1(_UNQUOTED_PASSWORD_RE, REDACTED_PASSWORD, "PASSWORD", result)
    result = _ENV_PASSWORD_RE.sub(_sub_env_password, result)
    result = _sub_high_entropy(result)

    return RedactionResult(redacted_text=result, count=count, tags=tags)
