import asyncio
import hashlib
import json
import math
import time
import uuid
from collections import OrderedDict
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any
from urllib.parse import urlparse, urlunparse

import httpx
import structlog

from app.pipeline.guard import resolve_and_validate_upstream_url
from app.pipeline.pricing import PROVIDER_BASE_URLS, count_messages_tokens, count_tokens

DEFAULT_FAILURE_THRESHOLD = 5
DEFAULT_COOLDOWN_SECONDS = 30.0
SANDBOX_INTER_TOKEN_DELAY_S = 0.015
MAX_CUSTOM_BREAKERS = 256
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
STREAM_DEADLINE_SECONDS = 120.0

logger = structlog.get_logger("bifrost.upstream")


class CircuitState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitOpenError(RuntimeError):
    def __init__(self, provider: str, retry_after_s: int) -> None:
        super().__init__(f"Circuit breaker open for provider '{provider}'")
        self.provider = provider
        self.retry_after_s = max(1, retry_after_s)


class UpstreamError(RuntimeError):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class CircuitBreaker:
    """Async per-provider circuit breaker: CLOSED -> OPEN (5 failures) -> HALF_OPEN (30s)."""

    def __init__(
        self,
        provider: str,
        *,
        failure_threshold: int = DEFAULT_FAILURE_THRESHOLD,
        cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.provider = provider
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self._clock = clock
        self._lock = asyncio.Lock()
        self.state = CircuitState.CLOSED
        self.consecutive_failures = 0
        self._opened_at: float | None = None
        self._probe_in_flight = False

    def seconds_until_retry(self) -> int:
        if self._opened_at is None:
            return max(1, math.ceil(self.cooldown_seconds))
        remaining = self.cooldown_seconds - (self._clock() - self._opened_at)
        return max(1, math.ceil(remaining))

    async def before_request(self) -> bool:
        async with self._lock:
            if self.state == CircuitState.CLOSED:
                return True
            if self.state == CircuitState.OPEN:
                if (
                    self._opened_at is not None
                    and self._clock() - self._opened_at >= self.cooldown_seconds
                ):
                    self.state = CircuitState.HALF_OPEN
                    self._probe_in_flight = True
                    logger.info("circuit_breaker_half_open", provider=self.provider)
                    return True
                return False
            # HALF_OPEN: permit a single probe request at a time.
            if self._probe_in_flight:
                return False
            self._probe_in_flight = True
            return True

    def release_probe_nowait(self) -> None:
        """Release an in-flight HALF_OPEN probe without closing or resetting failures."""
        self._probe_in_flight = False
        if self.state == CircuitState.HALF_OPEN:
            self.state = CircuitState.OPEN

    async def release_probe(self) -> None:
        async with self._lock:
            self.release_probe_nowait()

    async def record_success(self) -> None:
        async with self._lock:
            if self.state != CircuitState.CLOSED:
                logger.info("circuit_breaker_closed", provider=self.provider)
            self.state = CircuitState.CLOSED
            self.consecutive_failures = 0
            self._opened_at = None
            self._probe_in_flight = False

    async def record_failure(self) -> None:
        async with self._lock:
            self._probe_in_flight = False
            self.consecutive_failures += 1
            if (
                self.state == CircuitState.HALF_OPEN
                or self.consecutive_failures >= self.failure_threshold
            ):
                self.state = CircuitState.OPEN
                self._opened_at = self._clock()
                logger.warning(
                    "circuit_breaker_open",
                    provider=self.provider,
                    failures=self.consecutive_failures,
                    cooldown_seconds=self.cooldown_seconds,
                )


class CircuitBreakerRegistry:
    def __init__(
        self,
        *,
        failure_threshold: int = DEFAULT_FAILURE_THRESHOLD,
        cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        fallbacks: dict[str, tuple[str, str]] | None = None,
    ) -> None:
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self._clock = clock
        # Cross-provider fallback is opt-in; never silently reroute single-key BYOK requests.
        self._fallbacks = fallbacks or {}
        self._breakers: dict[str, CircuitBreaker] = {}
        self._custom_breakers: OrderedDict[str, CircuitBreaker] = OrderedDict()

    def get(self, provider: str) -> CircuitBreaker:
        breaker = self._breakers.get(provider)
        if breaker is None:
            breaker = CircuitBreaker(
                provider,
                failure_threshold=self.failure_threshold,
                cooldown_seconds=self.cooldown_seconds,
                clock=self._clock,
            )
            self._breakers[provider] = breaker
        return breaker

    def get_custom(self, provider: str, upstream_host: str) -> CircuitBreaker:
        key = f"{provider}:{upstream_host.lower()}"
        breaker = self._custom_breakers.get(key)
        if breaker is not None:
            self._custom_breakers.move_to_end(key)
            return breaker
        breaker = CircuitBreaker(
            key,
            failure_threshold=self.failure_threshold,
            cooldown_seconds=self.cooldown_seconds,
            clock=self._clock,
        )
        self._custom_breakers[key] = breaker
        while len(self._custom_breakers) > MAX_CUSTOM_BREAKERS:
            self._custom_breakers.popitem(last=False)
        return breaker

    def snapshot(self) -> dict[str, dict[str, Any]]:
        return {
            provider: {
                "state": breaker.state.value,
                "consecutive_failures": breaker.consecutive_failures,
                "seconds_until_retry": (
                    0 if breaker.state == CircuitState.CLOSED else breaker.seconds_until_retry()
                ),
            }
            for provider, breaker in self._breakers.items()
        }

    async def acquire_target(
        self,
        provider: str,
        model: str,
        *,
        upstream_host: str | None = None,
        extra_fallbacks: Sequence[tuple[str, str]] = (),
    ) -> tuple[str, str, CircuitBreaker]:
        if upstream_host:
            custom = self.get_custom(provider, upstream_host)
            if await custom.before_request():
                return provider, model, custom
            raise CircuitOpenError(custom.provider, custom.seconds_until_retry())

        primary = self.get(provider)
        if await primary.before_request():
            return provider, model, primary

        candidates: list[tuple[str, str]] = list(extra_fallbacks)
        if provider in self._fallbacks:
            candidates.append(self._fallbacks[provider])

        for fb_provider, fb_model in candidates:
            fb_breaker = self.get(fb_provider)
            if await fb_breaker.before_request():
                logger.warning(
                    "circuit_breaker_fallback",
                    from_provider=provider,
                    to_provider=fb_provider,
                    to_model=fb_model,
                )
                return fb_provider, fb_model, fb_breaker

        raise CircuitOpenError(provider, primary.seconds_until_retry())


def create_http_client(*, http2: bool = True) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        http2=http2,
        timeout=httpx.Timeout(connect=5.0, read=60.0, write=10.0, pool=5.0),
        follow_redirects=False,
    )


def normalize_chat_completions_url(base_or_full_url: str) -> str:
    parsed = urlparse(base_or_full_url.strip())
    path = parsed.path.rstrip("/")
    if path.endswith("/chat/completions"):
        return urlunparse(parsed._replace(path=path))
    if path.endswith(("/v1", "/v1beta/openai", "/openai")):
        new_path = f"{path}/chat/completions"
    else:
        new_path = f"{path}/v1/chat/completions"
    return urlunparse(parsed._replace(path=new_path))


def _pin_url_to_ip(url: str, pinned_ip: str) -> tuple[str, str, str]:
    parsed = urlparse(url)
    hostname = parsed.hostname or ""
    port = parsed.port
    default_port = 443 if parsed.scheme == "https" else 80
    ip_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    if port is not None and port != default_port:
        pinned_netloc = f"{ip_host}:{port}"
        host_header = f"{hostname}:{port}"
    else:
        pinned_netloc = ip_host
        host_header = hostname
    pinned_url = urlunparse(parsed._replace(netloc=pinned_netloc))
    return pinned_url, host_header, hostname


async def resolve_live_target(
    provider: str,
    custom_upstream_url: str | None,
) -> tuple[str, str | None]:
    """Return (chat_completions_url, pinned_ip). Custom URLs are SSRF-validated and IP-pinned."""
    if custom_upstream_url:
        normalized = normalize_chat_completions_url(custom_upstream_url.strip())
        validated_url, pinned_ip = await resolve_and_validate_upstream_url(normalized)
        return validated_url, pinned_ip

    base = PROVIDER_BASE_URLS.get(provider)
    if not base:
        raise ValueError(f"No default upstream URL configured for provider '{provider}'")
    return normalize_chat_completions_url(base), None


def _build_live_request(
    client: httpx.AsyncClient,
    *,
    payload: dict[str, Any],
    api_key: str,
    target_url: str,
    stream: bool,
    pinned_ip: str | None,
) -> httpx.Request:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "text/event-stream" if stream else "application/json",
    }
    extensions: dict[str, Any] = {}
    request_url = target_url
    if pinned_ip is not None:
        request_url, host_header, sni_hostname = _pin_url_to_ip(target_url, pinned_ip)
        headers["Host"] = host_header
        if urlparse(target_url).scheme == "https" and sni_hostname:
            # Preserve TLS SNI and cert hostname check against the pinned IP.
            extensions["sni_hostname"] = sni_hostname

    return client.build_request(
        "POST",
        request_url,
        json=payload,
        headers=headers,
        extensions=extensions,
    )


@dataclass
class StreamMetrics:
    model_served: str
    input_tokens: int = 0
    output_tokens: int = 0
    finish_reasons: list[str] = field(default_factory=lambda: ["stop"])
    ttft_ms: float = 0.0
    completed: bool = False
    saw_error: bool = False
    cacheable: bool = True
    _saw_token: bool = False
    _buffered_bytes: int = 0
    _finish_set: set[str] = field(default_factory=set)
    _output_chunks: list[str] = field(default_factory=list)


def _extract_last_user_prompt(messages: Sequence[dict[str, Any]]) -> str:
    for message in reversed(messages):
        if message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            parts = [
                part.get("text", "")
                for part in content
                if isinstance(part, dict) and part.get("type") == "text"
            ]
            joined = " ".join(p for p in parts if isinstance(p, str)).strip()
            if joined:
                return joined
    return ""


def generate_sandbox_reply(messages: Sequence[dict[str, Any]], model: str) -> str:
    prompt = _extract_last_user_prompt(messages)
    low = prompt.lower()
    norm = " ".join(low.strip("?.! ").split())

    if norm in {
        "what is the capital of japan",
        "capital of japan",
        "japan's capital",
    }:
        return "[Bifrost Sandbox] Tokyo is the capital of Japan."
    if norm in {
        "prove the halting problem is undecidable",
        "outline a proof that the halting problem is undecidable",
        "prove rigorously that the halting problem is undecidable using diagonalization, "
        "then design a bounded static-analysis approximation for a distributed task scheduler "
        "and analyze its false-positive trade-offs",
    }:
        return (
            "[Bifrost Sandbox] Proof outline (diagonalization):\n"
            "- Assume a total decider `H(P, x)` returns `true` iff `P` halts on input `x`.\n"
            "- Define `D(P)`: run `H(P, P)`; loop forever if `true`, otherwise halt.\n"
            "- Evaluate `D(D)`: `H(D, D) == true` forces looping; `false` forces halting.\n"
            "- Contradiction—no total decider `H` exists for arbitrary programs.\n\n"
            "Bounded static-analysis trade-off: enforce step/depth budgets or restrict tasks "
            "to a finite DAG. This preserves soundness (no missed non-termination) at the cost "
            "of false positives, rejecting some valid dynamic workflows."
        )
    if norm in {
        "compare tcp and udp",
        "what is the difference between tcp and udp",
        "difference between tcp and udp",
        "tcp vs udp",
    }:
        return (
            "[Bifrost Sandbox]\n"
            "- **Connection state:** TCP is connection-oriented (3-way handshake); "
            "UDP is connectionless.\n"
            "- **Ordering & delivery:** TCP guarantees ordered delivery with retransmits; "
            "UDP is best-effort and unordered.\n"
            "- **Congestion control:** TCP throttles on packet loss; "
            "UDP has no built-in flow or congestion control.\n"
            "- **Latency & use cases:** TCP favors reliability (HTTP, SQL, SSH); "
            "UDP favors low latency (DNS, voice/video, gaming)."
        )
    if norm in {
        "my webhook failed with http 500 on staging",
        "debug why my webhook failed",
        "webhook failed",
    }:
        prefix = (
            "[Bifrost Sandbox] Bifrost redacted detected PII and secret tokens before dispatch, "
            "so no raw secrets left the gateway.\n\n"
            if "[REDACTED_" in prompt
            else "[Bifrost Sandbox] "
        )
        return (
            f"{prefix}Webhook debugging checklist:\n"
            "- Check the target endpoint's HTTP status "
            "(`401`/`403` auth vs. `400`/`422` payload).\n"
            "- Verify the HMAC signature header matches the raw body with the active secret.\n"
            "- Confirm DNS/TLS reachability, firewall allowlists, and response timeouts.\n"
            "- Inspect idempotency keys and retry logs for duplicate or dropped deliveries."
        )

    digest = hashlib.sha256(f"{model}:{prompt}".encode()).hexdigest()[:8]
    snippet = prompt[:80] + ("..." if len(prompt) > 80 else "")
    hint = "Add a key in Settings → BYOK Live Mode to proxy real LLM responses."
    if snippet:
        return (
            f"[Bifrost Sandbox] [{model} #{digest}] Processed your request: "
            f'"{snippet}". No external LLM API was called. {hint}'
        )
    return (
        f"[Bifrost Sandbox] [{model} #{digest}] Ready. "
        f"Send a message to test routing, streaming, and telemetry at zero API spend. {hint}"
    )


def build_sandbox_completion(
    messages: Sequence[dict[str, Any]],
    model: str,
    *,
    prompt_tokens: int | None = None,
) -> tuple[dict[str, Any], int, int]:
    reply = generate_sandbox_reply(messages, model)
    in_tokens = (
        prompt_tokens if prompt_tokens is not None else count_messages_tokens(messages, model)
    )
    out_tokens = count_tokens(reply, model)
    body = {
        "id": f"chatcmpl-sbx-{uuid.uuid4().hex[:16]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": reply},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": in_tokens,
            "completion_tokens": out_tokens,
            "total_tokens": in_tokens + out_tokens,
        },
    }
    return body, in_tokens, out_tokens


async def stream_sandbox_completion(
    messages: Sequence[dict[str, Any]],
    model: str,
    metrics: StreamMetrics,
    *,
    request_start: float,
    include_usage: bool = False,
    inter_token_delay_s: float = SANDBOX_INTER_TOKEN_DELAY_S,
) -> AsyncIterator[bytes]:
    reply = generate_sandbox_reply(messages, model)
    completion_id = f"chatcmpl-sbx-{uuid.uuid4().hex[:16]}"
    created = int(time.time())
    words = reply.split(" ")

    role_chunk = {
        "id": completion_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [
            {
                "index": 0,
                "delta": {"role": "assistant", "content": ""},
                "finish_reason": None,
            }
        ],
    }
    yield f"data: {json.dumps(role_chunk)}\n\n".encode()

    for idx, word in enumerate(words):
        if idx > 0 and inter_token_delay_s > 0:
            await asyncio.sleep(inter_token_delay_s)
        piece = word if idx == 0 else f" {word}"
        if not metrics._saw_token:
            metrics._saw_token = True
            metrics.ttft_ms = (time.perf_counter() - request_start) * 1000
        metrics._output_chunks.append(piece)
        chunk = {
            "id": completion_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}],
        }
        yield f"data: {json.dumps(chunk)}\n\n".encode()

    metrics.output_tokens = count_tokens("".join(metrics._output_chunks), model)
    metrics.finish_reasons = ["stop"]

    stop_chunk = {
        "id": completion_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
    }
    yield f"data: {json.dumps(stop_chunk)}\n\n".encode()

    if include_usage:
        usage_chunk = {
            "id": completion_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [],
            "usage": {
                "prompt_tokens": metrics.input_tokens,
                "completion_tokens": metrics.output_tokens,
                "total_tokens": metrics.input_tokens + metrics.output_tokens,
            },
        }
        yield f"data: {json.dumps(usage_chunk)}\n\n".encode()

    metrics.completed = True
    yield b"data: [DONE]\n\n"


async def _read_bounded_bytes(
    response: httpx.Response, *, max_bytes: int = MAX_RESPONSE_BYTES
) -> bytes:
    chunks: list[bytes] = []
    total = 0
    async for chunk in response.aiter_bytes():
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            raise ValueError(f"Upstream response exceeds {max_bytes} bytes limit")
        chunks.append(chunk)
    return b"".join(chunks)


def _buffer_output_piece(metrics: StreamMetrics, piece: str) -> None:
    if not piece or not metrics.cacheable or metrics.saw_error:
        return
    piece_bytes = len(piece.encode("utf-8", errors="ignore"))
    if metrics._buffered_bytes + piece_bytes > MAX_RESPONSE_BYTES:
        metrics.cacheable = False
        metrics._output_chunks.clear()
        return
    metrics._buffered_bytes += piece_bytes
    metrics._output_chunks.append(piece)


async def execute_live_json(
    client: httpx.AsyncClient,
    breaker: CircuitBreaker,
    *,
    payload: dict[str, Any],
    api_key: str,
    target_url: str,
    pinned_ip: str | None,
) -> tuple[int, dict[str, Any]]:
    try:
        request = _build_live_request(
            client,
            payload=payload,
            api_key=api_key,
            target_url=target_url,
            stream=False,
            pinned_ip=pinned_ip,
        )
        response = await client.send(request, stream=True)
    except httpx.PoolTimeout as exc:
        breaker.release_probe_nowait()
        raise UpstreamError(503, "Upstream connection pool exhausted") from exc
    except httpx.TimeoutException as exc:
        await breaker.record_failure()
        raise UpstreamError(504, "Upstream provider timed out") from exc
    except httpx.TransportError as exc:
        await breaker.record_failure()
        raise UpstreamError(502, "Upstream provider connection error") from exc
    except BaseException:
        breaker.release_probe_nowait()
        raise

    try:
        if response.status_code >= 500:
            await breaker.record_failure()
            raise UpstreamError(response.status_code, f"Upstream error ({response.status_code})")

        raw_body = await _read_bounded_bytes(response)
    except UpstreamError:
        raise
    except ValueError as exc:
        breaker.release_probe_nowait()
        raise UpstreamError(502, str(exc)) from exc
    except httpx.TimeoutException as exc:
        await breaker.record_failure()
        raise UpstreamError(504, "Upstream provider timed out") from exc
    except httpx.TransportError as exc:
        await breaker.record_failure()
        raise UpstreamError(502, "Upstream provider connection error") from exc
    except BaseException:
        breaker.release_probe_nowait()
        raise
    finally:
        await response.aclose()

    # Do not trip or reset the breaker on 4xx? Actually 4xx proves upstream is reachable.
    if response.status_code < 400:
        await breaker.record_success()
    else:
        breaker.release_probe_nowait()
    try:
        data = json.loads(raw_body)
    except ValueError as exc:
        raise UpstreamError(502, "Upstream returned invalid JSON") from exc
    return response.status_code, data


def _update_metrics_from_sse_line(
    line: str,
    metrics: StreamMetrics,
    request_start: float,
) -> None:
    if not line.startswith("data:"):
        return
    raw = line[5:].strip()
    if not raw:
        return
    if raw == "[DONE]":
        if not metrics.saw_error:
            metrics.completed = True
        return
    try:
        event = json.loads(raw)
    except ValueError:
        return
    if not isinstance(event, dict):
        return
    if event.get("error"):
        metrics.saw_error = True
        metrics.completed = False
        return
    model = event.get("model")
    if isinstance(model, str) and model:
        metrics.model_served = model
    choices = event.get("choices")
    if isinstance(choices, list):
        for choice in choices:
            if not isinstance(choice, dict):
                continue
            delta = choice.get("delta")
            if isinstance(delta, dict):
                content = delta.get("content")
                if isinstance(content, str) and content:
                    if not metrics._saw_token:
                        metrics._saw_token = True
                        metrics.ttft_ms = (time.perf_counter() - request_start) * 1000
                    _buffer_output_piece(metrics, content)
                tool_calls = delta.get("tool_calls")
                if isinstance(tool_calls, list):
                    for tc in tool_calls:
                        if not isinstance(tc, dict):
                            continue
                        fn = tc.get("function")
                        if not isinstance(fn, dict):
                            continue
                        for field_name in ("name", "arguments"):
                            val = fn.get(field_name)
                            if isinstance(val, str) and val:
                                if not metrics._saw_token:
                                    metrics._saw_token = True
                                    metrics.ttft_ms = (
                                        time.perf_counter() - request_start
                                    ) * 1000
                                _buffer_output_piece(metrics, val)
            reason = choice.get("finish_reason")
            if isinstance(reason, str) and reason:
                metrics._finish_set.add(reason)
                if reason.strip().lower() in {"error", "content_filter"}:
                    metrics.saw_error = True
                    metrics.completed = False
                elif not metrics.saw_error:
                    metrics.completed = True
    usage = event.get("usage")
    if isinstance(usage, dict):
        in_tok = usage.get("prompt_tokens")
        out_tok = usage.get("completion_tokens")
        if isinstance(in_tok, int):
            metrics.input_tokens = in_tok
        if isinstance(out_tok, int):
            metrics.output_tokens = out_tok


async def open_live_stream(
    client: httpx.AsyncClient,
    breaker: CircuitBreaker,
    *,
    payload: dict[str, Any],
    api_key: str,
    target_url: str,
    pinned_ip: str | None,
    metrics: StreamMetrics,
    request_start: float,
    stream_deadline_s: float = STREAM_DEADLINE_SECONDS,
) -> tuple[int, AsyncIterator[bytes] | dict[str, Any]]:
    """Open a streaming upstream request with zero-buffer SSE pass-through."""
    stream_payload = dict(payload)
    stream_opts = stream_payload.get("stream_options")
    if isinstance(stream_opts, dict):
        stream_payload["stream_options"] = {**stream_opts, "include_usage": True}
    else:
        stream_payload["stream_options"] = {"include_usage": True}

    try:
        request = _build_live_request(
            client,
            payload=stream_payload,
            api_key=api_key,
            target_url=target_url,
            stream=True,
            pinned_ip=pinned_ip,
        )
        response = await client.send(request, stream=True)
    except httpx.PoolTimeout as exc:
        breaker.release_probe_nowait()
        raise UpstreamError(503, "Upstream connection pool exhausted") from exc
    except httpx.TimeoutException as exc:
        await breaker.record_failure()
        raise UpstreamError(504, "Upstream provider timed out") from exc
    except httpx.TransportError as exc:
        await breaker.record_failure()
        raise UpstreamError(502, "Upstream provider connection error") from exc
    except BaseException:
        breaker.release_probe_nowait()
        raise

    if response.status_code >= 500:
        try:
            await _read_bounded_bytes(response)
        except Exception:
            pass
        await response.aclose()
        await breaker.record_failure()
        raise UpstreamError(response.status_code, f"Upstream error ({response.status_code})")

    if response.status_code >= 400:
        try:
            raw_body = await _read_bounded_bytes(response)
        except ValueError:
            raw_body = b""
        await response.aclose()
        breaker.release_probe_nowait()
        try:
            err_json = json.loads(raw_body)
        except ValueError:
            err_json = {"error": {"message": f"Upstream returned HTTP {response.status_code}"}}
        return response.status_code, err_json

    async def _iter_sse() -> AsyncIterator[bytes]:
        line_buffer = ""
        failed = False
        cancelled = False
        deadline = time.monotonic() + stream_deadline_s
        try:
            async for chunk in response.aiter_bytes():
                if time.monotonic() > deadline:
                    failed = True
                    metrics.completed = False
                    await breaker.record_failure()
                    raise UpstreamError(504, "Upstream stream exceeded deadline")
                if not chunk:
                    continue
                # Yield raw bytes immediately before parsing telemetry metadata.
                yield chunk
                line_buffer += chunk.decode("utf-8", errors="ignore")
                while "\n" in line_buffer:
                    line, line_buffer = line_buffer.split("\n", 1)
                    _update_metrics_from_sse_line(line.strip(), metrics, request_start)
            if line_buffer.strip():
                _update_metrics_from_sse_line(line_buffer.strip(), metrics, request_start)
        except (asyncio.CancelledError, GeneratorExit):
            cancelled = True
            metrics.completed = False
            # Release synchronously so GeneratorExit never awaits inside cleanup.
            breaker.release_probe_nowait()
            raise
        except (httpx.TimeoutException, httpx.TransportError):
            failed = True
            metrics.completed = False
            await breaker.record_failure()
            raise
        finally:
            if metrics.saw_error:
                metrics.completed = False
            if not failed and not cancelled:
                await breaker.record_success()
            if metrics._finish_set:
                metrics.finish_reasons = sorted(metrics._finish_set)
            if metrics.output_tokens == 0 and metrics._output_chunks:
                metrics.output_tokens = count_tokens(
                    "".join(metrics._output_chunks), metrics.model_served
                )
            await response.aclose()

    return response.status_code, _iter_sse()
