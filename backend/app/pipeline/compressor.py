import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.pipeline.pricing import count_messages_tokens, count_tokens

ACTIVE_WINDOW_TURNS = 6
LONG_USER_TOKEN_THRESHOLD = 120
PREVIEW_CHARS = 240
MAX_JSON_BRACE_STARTS = 200
MAX_JSON_SCAN_BYTES = 32768
MAX_SHIELDS = 256
MAX_SHIELD_RESTORE_PASSES = 4


class _TooManyShields(Exception):
    pass

_FENCED_CODE_RE = re.compile(r"```[\s\S]*?```|~~~[\s\S]*?~~~")
_UNCLOSED_FENCE_RE = re.compile(r"(?:```|~~~)[\s\S]*$")
MIN_COMPRESS_CHARS = 32
MIN_COMPRESS_TOKENS = 10
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
_URL_RE = re.compile(r"https?://[^\s<>)\"']+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")

# Deterministic boilerplate and verbose phrase rewrites that preserve meaning.
_PHRASE_REWRITES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"(?i)^(?:hello|hi|hey)(?:\s+there(?:[,!.\s]+|$)|[,!]\s+)"
            r"(?:i\s+hope\s+(?:you\s+are\s+doing|this\s+finds\s+you)\s+well[.!\s]*)?"
        ),
        "",
    ),
    (re.compile(r"(?i)^good\s+(?:morning|afternoon|evening)[,!.\s]+"), ""),
    (re.compile(r"(?i)\bi\s+hope\s+(?:you\s+are\s+doing|this\s+finds\s+you)\s+well[.!\s]*"), ""),
    (
        re.compile(
            r"(?i)\b(?:thank\s+you(?:\s+so\s+much|\s+very\s+much)?\s+in\s+advance|"
            r"thanks\s+in\s+advance)(?:\s+for\s+your\s+(?:help|time|assistance))?[.!\s]*"
        ),
        "",
    ),
    (
        re.compile(
            r"(?i)\bplease\s+let\s+me\s+know\s+if\s+you\s+(?:need|have)\s+"
            r"(?:anything\s+else|any\s+questions)[.!\s]*"
        ),
        "",
    ),
    (re.compile(r"(?i)\bin\s+order\s+to\b"), "to"),
    (re.compile(r"(?i)\bdue\s+to\s+the\s+fact\s+that\b"), "because"),
    (re.compile(r"(?i)\bat\s+this\s+point\s+in\s+time\b"), "now"),
    (re.compile(r"(?i)\bfor\s+the\s+purpose\s+of\b"), "for"),
    (re.compile(r"(?i)\bin\s+the\s+event\s+that\b"), "if"),
    (re.compile(r"(?i)\bplease\s+note\s+that\s+"), ""),
    (re.compile(r"(?i)\bas\s+a\s+matter\s+of\s+fact,?\s*"), ""),
)

# Low-information filler terms pruned only on long user turns (>120 tokens)
# in balanced / aggressive profiles.
_FILLER_RE = re.compile(
    r"(?i)\b(?:"
    r"actually|basically|literally|honestly|really|very|quite|somewhat|"
    r"kind\s+of|sort\s+of|pretty\s+much|you\s+know|i\s+mean|"
    r"to\s+be\s+honest|if\s+you\s+don't\s+mind|could\s+you\s+please|"
    r"would\s+you\s+kindly|please\s+be\s+aware\s+that"
    r")\b,?\s*"
)

_AGGRESSIVE_FILLER_RE = re.compile(
    r"(?i)\b(?:"
    r"just|simply|obviously|clearly|essentially|generally\s+speaking|"
    r"that\s+being\s+said|in\s+other\s+words|as\s+you\s+may\s+know|"
    r"it\s+is\s+important\s+to\s+note\s+that"
    r")\b,?\s*"
)


@dataclass(frozen=True)
class CompressionResult:
    messages: list[dict[str, Any]]
    tokens_in_orig: int
    tokens_in_sent: int
    tokens_saved: int
    diff_payload: dict[str, Any]


def _extract_json_spans(text: str) -> list[tuple[int, int]]:
    """Find balanced top-level {...} and [...] substrings that parse as valid JSON."""
    spans: list[tuple[int, int]] = []
    n = len(text)
    i = 0
    brace_starts = 0
    scanned_bytes = 0
    while i < n and brace_starts < MAX_JSON_BRACE_STARTS and scanned_bytes < MAX_JSON_SCAN_BYTES:
        ch = text[i]
        if ch not in "{[":
            i += 1
            continue
        brace_starts += 1
        open_ch = ch
        close_ch = "}" if ch == "{" else "]"
        depth = 0
        in_str = False
        escape = False
        j = i
        matched_end: int | None = None
        while j < n and scanned_bytes < MAX_JSON_SCAN_BYTES:
            scanned_bytes += 1
            c = text[j]
            if in_str:
                if escape:
                    escape = False
                elif c == "\\":
                    escape = True
                elif c == '"':
                    in_str = False
            else:
                if c == '"':
                    in_str = True
                elif c == open_ch:
                    depth += 1
                elif c == close_ch:
                    depth -= 1
                    if depth == 0:
                        candidate = text[i : j + 1]
                        if len(candidate) >= 2 and (":" in candidate or "," in candidate):
                            try:
                                parsed = json.loads(candidate)
                                if isinstance(parsed, (dict, list)):
                                    matched_end = j + 1
                            except ValueError:
                                pass
                        break
            j += 1
        if matched_end is not None:
            spans.append((i, matched_end))
            i = matched_end
        else:
            i += 1
    return spans


def _shield_segments(text: str) -> tuple[str, list[tuple[str, str]], str, bool]:
    """Replace code blocks, inline code, URLs, and valid JSON with immutable tokens."""
    shields: list[tuple[str, str]] = []
    prefix = "__BFSHIELD_"
    while prefix in text:
        prefix += "X_"

    def _add(raw: str) -> str:
        if len(shields) >= MAX_SHIELDS:
            raise _TooManyShields
        token = f"{prefix}{len(shields)}__"
        shields.append((token, raw))
        return token

    try:
        # 1. Fenced code blocks (closed first, then unclosed tail) stay byte-identical.
        work = _FENCED_CODE_RE.sub(lambda m: _add(m.group(0)), text)
        work = _UNCLOSED_FENCE_RE.sub(lambda m: _add(m.group(0)), work)

        # 2. Inline backtick code spans.
        work = _INLINE_CODE_RE.sub(lambda m: _add(m.group(0)), work)

        # 3. Valid JSON payloads.
        json_spans = _extract_json_spans(work)
        if json_spans:
            parts: list[str] = []
            cursor = 0
            for start, end in json_spans:
                parts.append(work[cursor:start])
                parts.append(_add(work[start:end]))
                cursor = end
            parts.append(work[cursor:])
            work = "".join(parts)

        # 4. URLs.
        work = _URL_RE.sub(lambda m: _add(m.group(0)), work)
    except _TooManyShields:
        return text, [], prefix, True
    return work, shields, prefix, False


def _restore_shields(
    text: str,
    shields: Sequence[tuple[str, str]],
    *,
    prefix: str = "__BFSHIELD_",
) -> str:
    if not shields:
        return text
    lookup = dict(shields)
    pattern = re.compile(rf"{re.escape(prefix)}\d+__")
    result = text
    for _ in range(MAX_SHIELD_RESTORE_PASSES):
        replaced = False

        def _sub(match: re.Match[str]) -> str:
            nonlocal replaced
            tok = match.group(0)
            raw = lookup.get(tok)
            if raw is None:
                return tok
            replaced = True
            return raw

        result = pattern.sub(_sub, result)
        if not replaced or prefix not in result:
            break
    return result


def _has_tool_activity(messages: Sequence[dict[str, Any]]) -> bool:
    return any(m.get("role") == "tool" or bool(m.get("tool_calls")) for m in messages)


def _collapse_whitespace(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines: list[str] = []
    for line in normalized.split("\n"):
        stripped_right = line.rstrip(" \t")
        leading_len = len(stripped_right) - len(stripped_right.lstrip(" \t"))
        leading = stripped_right[:leading_len]
        body = _MULTI_SPACE_RE.sub(" ", stripped_right[leading_len:])
        lines.append(leading + body)
    joined = "\n".join(lines)
    return _MULTI_NEWLINE_RE.sub("\n\n", joined).strip("\n")


def _compress_text(text: str, *, role: str, profile: str, orig_tokens: int) -> str:
    if not text:
        return text
    # Never mutate system or developer prompts across any profile.
    if role in {"system", "developer"}:
        return text
    if len(text.strip()) < MIN_COMPRESS_CHARS or orig_tokens < MIN_COMPRESS_TOKENS:
        return text

    work, shields, prefix, overflow = _shield_segments(text)
    if overflow:
        return text

    # Pass 1: Whitespace collapse.
    work = _collapse_whitespace(work)

    # Pass 2: Redundant boilerplate greetings & filler phrases.
    for pattern, replacement in _PHRASE_REWRITES:
        work = pattern.sub(replacement, work)

    # Pass 3: Lossy filler-word pruning strictly in aggressive profile.
    if role == "user" and orig_tokens > LONG_USER_TOKEN_THRESHOLD and profile == "aggressive":
        work = _FILLER_RE.sub("", work)
        work = _AGGRESSIVE_FILLER_RE.sub("", work)

    # Re-collapse whitespace introduced by removals, then restore protected segments verbatim.
    work = _collapse_whitespace(work)
    restored = _restore_shields(work, shields, prefix=prefix)
    return restored


def _dedupe_old_turns(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove repeated non-system turns older than ACTIVE_WINDOW_TURNS, keeping latest copy."""
    if _has_tool_activity(messages):
        return messages
    protected = {"system", "developer"}
    non_system_indices = [idx for idx, m in enumerate(messages) if m.get("role") not in protected]
    if len(non_system_indices) <= ACTIVE_WINDOW_TURNS:
        return messages

    older_indices = set(non_system_indices[:-ACTIVE_WINDOW_TURNS])
    seen: set[str] = set()
    keep = [True] * len(messages)

    for idx in range(len(messages) - 1, -1, -1):
        msg = messages[idx]
        if msg.get("role") in protected:
            continue
        content = msg.get("content")
        if not isinstance(content, str):
            continue
        sig = f"{msg.get('role')}:{_collapse_whitespace(content).lower()}"
        if idx in older_indices and sig in seen:
            keep[idx] = False
        else:
            seen.add(sig)

    return [msg for idx, msg in enumerate(messages) if keep[idx]]


def _preview_text(messages: Sequence[dict[str, Any]]) -> str:
    parts: list[str] = []
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, str) and content:
            parts.append(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    txt = part.get("text")
                    if isinstance(txt, str) and txt:
                        parts.append(txt)
    joined = " | ".join(parts)
    if len(joined) > PREVIEW_CHARS:
        return f"{joined[:PREVIEW_CHARS]}..."
    return joined


def compress_messages(
    messages: Sequence[dict[str, Any]],
    profile: str = "balanced",
    *,
    model: str | None = None,
) -> CompressionResult:
    """Deterministically compress prompt messages while preserving code, JSON, and URLs."""
    norm_profile = (profile or "balanced").lower()
    if norm_profile not in {"quality", "eco", "balanced", "aggressive"}:
        norm_profile = "balanced"

    orig_list = [dict(m) for m in messages]
    tokens_in_orig = count_messages_tokens(orig_list, model)
    orig_preview = _preview_text(orig_list)

    deduped = _dedupe_old_turns(orig_list) if norm_profile == "aggressive" else orig_list
    compressed_list: list[dict[str, Any]] = []
    changed = len(deduped) != len(orig_list)
    token_cache: dict[str, int] = {}

    def _cached_tokens(text: str) -> int:
        if text not in token_cache:
            token_cache[text] = count_tokens(text, model)
        return token_cache[text]

    for msg in deduped:
        role = str(msg.get("role", ""))
        new_msg = dict(msg)
        if role == "tool" or msg.get("tool_calls"):
            compressed_list.append(new_msg)
            continue
        content = msg.get("content")
        if isinstance(content, str):
            orig_msg_tokens = _cached_tokens(content)
            candidate = _compress_text(
                content, role=role, profile=norm_profile, orig_tokens=orig_msg_tokens
            )
            if candidate and candidate != content and _cached_tokens(candidate) < orig_msg_tokens:
                new_msg["content"] = candidate
                changed = True
        elif isinstance(content, list):
            new_parts = []
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    txt = part.get("text")
                    if isinstance(txt, str):
                        orig_part_tokens = _cached_tokens(txt)
                        candidate = _compress_text(
                            txt, role=role, profile=norm_profile, orig_tokens=orig_part_tokens
                        )
                        if (
                            candidate
                            and candidate != txt
                            and _cached_tokens(candidate) < orig_part_tokens
                        ):
                            new_part = dict(part)
                            new_part["text"] = candidate
                            new_parts.append(new_part)
                            changed = True
                            continue
                new_parts.append(part)
            new_msg["content"] = new_parts
        compressed_list.append(new_msg)

    tokens_in_sent = count_messages_tokens(compressed_list, model) if changed else tokens_in_orig
    if tokens_in_sent >= tokens_in_orig:
        compressed_list = orig_list
        tokens_in_sent = tokens_in_orig

    tokens_saved = max(0, tokens_in_orig - tokens_in_sent)
    ratio = round(tokens_in_sent / tokens_in_orig, 4) if tokens_in_orig > 0 else 1.0
    comp_preview = _preview_text(compressed_list)

    return CompressionResult(
        messages=compressed_list,
        tokens_in_orig=tokens_in_orig,
        tokens_in_sent=tokens_in_sent,
        tokens_saved=tokens_saved,
        diff_payload={
            "original_preview": orig_preview,
            "compressed_preview": comp_preview,
            "tokens_orig": tokens_in_orig,
            "tokens_sent": tokens_in_sent,
            "ratio": ratio,
        },
    )
