import asyncio
import json
import re
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlparse

import structlog
from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    field_validator,
)
from starlette.background import BackgroundTask

from app.pipeline.cache import (
    SemanticCache,
    should_bypass_cache,
    stream_cached_completion,
)
from app.pipeline.compressor import compress_messages
from app.pipeline.guard import (
    authenticate_api_key,
    check_daily_budget,
    check_rate_limit,
    extract_client_ip,
    get_daily_key_spent_usd,
    reconcile_daily_budget,
    reserve_daily_budget,
)
from app.pipeline.pricing import (
    calculate_cost,
    count_messages_tokens,
    infer_provider,
    list_models,
    match_registered_model,
)
from app.pipeline.redactor import redact_text
from app.pipeline.router import ComplexityRouter, latest_user_query_text
from app.pipeline.telemetry import TelemetryRecord, persist_request_telemetry
from app.pipeline.upstream import (
    CircuitOpenError,
    StreamMetrics,
    UpstreamError,
    build_sandbox_completion,
    create_http_client,
    execute_live_json,
    open_live_stream,
    resolve_live_target,
    stream_sandbox_completion,
)

router = APIRouter(prefix="/v1", tags=["proxy"])
logger = structlog.get_logger("bifrost.proxy")
DEFAULT_RESERVE_OUTPUT_TOKENS = 1024
_PENDING_SETTLE_TASKS: set[asyncio.Task[Any]] = set()
_CACHE_SCOPE_KEYS = (
    "temperature",
    "top_p",
    "presence_penalty",
    "frequency_penalty",
    "max_tokens",
    "max_completion_tokens",
    "response_format",
    "stop",
    "seed",
)
BIFROST_EXPOSED_HEADERS = [
    "X-Bifrost-Trace-Id", "X-Bifrost-Mode", "X-Bifrost-Cache", "X-Bifrost-Similarity",
    "X-Bifrost-Model-Served", "X-Bifrost-Tokens-Saved", "X-Bifrost-Cost-Saved-Usd",
    "X-Bifrost-Overhead-Ms", "X-Bifrost-Redactions", "X-Bifrost-Complexity-Score",
    "X-Bifrost-Escalated",
]


def _is_printable_ascii(value: str) -> bool:
    return bool(value) and value.isascii() and all(33 <= ord(ch) <= 126 for ch in value)


def _extract_upstream_host(url: str) -> str:
    parsed = urlparse(url)
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Upstream URL must not contain embedded credentials")
    hostname = (parsed.hostname or "").lower()
    if not hostname:
        return ""
    port = parsed.port
    default_port = 443 if parsed.scheme == "https" else 80
    host_fmt = f"[{hostname}]" if ":" in hostname else hostname
    if port is not None and port != default_port:
        return f"{host_fmt}:{port}"
    return host_fmt


_ALLOWED_PROFILES = frozenset({"eco", "balanced", "quality", "aggressive"})
_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9._:@/-]+$")


def _safe_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    if match_registered_model(model) is None:
        return 0.0
    return calculate_cost(model, input_tokens, output_tokens)


def _safe_costs(
    baseline_model: str,
    served_model: str,
    tokens_in_orig: int,
    tokens_in_sent: int,
    tokens_out: int,
) -> tuple[float, float]:
    base = (
        calculate_cost(baseline_model, tokens_in_orig, tokens_out)
        if match_registered_model(baseline_model) is not None
        else 0.0
    )
    actual = (
        calculate_cost(served_model, tokens_in_sent, tokens_out)
        if match_registered_model(served_model) is not None
        else 0.0
    )
    return round(base, 8), round(actual, 8)


class ChatCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    model: str = Field(min_length=1, max_length=128)
    messages: list[dict[str, Any]] = Field(min_length=1)
    stream: bool = False
    temperature: StrictFloat | StrictInt | None = Field(default=None, ge=0.0, le=2.0)
    top_p: StrictFloat | StrictInt | None = Field(default=None, ge=0.0, le=1.0)
    n: StrictInt | None = Field(default=None, ge=1, le=16)
    max_tokens: StrictInt | None = Field(default=None, ge=1)
    max_completion_tokens: StrictInt | None = Field(default=None, ge=1)
    presence_penalty: StrictFloat | StrictInt | None = Field(default=None, ge=-2.0, le=2.0)
    frequency_penalty: StrictFloat | StrictInt | None = Field(default=None, ge=-2.0, le=2.0)

    @field_validator("model")
    @classmethod
    def _validate_model(cls, value: str) -> str:
        if not _MODEL_NAME_RE.fullmatch(value) or ".." in value.split("/"):
            raise ValueError("Invalid model identifier")
        return value


def _headers(
    ctx: dict[str, Any], *, model: str, saved_tok: int, saved_usd: float, stream: bool = False
) -> dict[str, str]:
    h = {
        "X-Bifrost-Trace-Id": ctx["trace_id"],
        "X-Bifrost-Mode": ctx["mode"],
        "X-Bifrost-Cache": ctx["cache_status"],
        "X-Bifrost-Model-Served": model,
        "X-Bifrost-Tokens-Saved": str(saved_tok),
        "X-Bifrost-Cost-Saved-Usd": f"{saved_usd:.6f}",
        "X-Bifrost-Overhead-Ms": f"{ctx['overhead_ms']:.2f}",
        "X-Bifrost-Redactions": str(ctx["redaction_count"]),
        "X-Bifrost-Escalated": "true" if ctx.get("escalated") else "false",
    }
    if ctx.get("complexity_score") is not None:
        h["X-Bifrost-Complexity-Score"] = f"{ctx['complexity_score']:.4f}"
    if ctx["cache_status"] == "L2_SEMANTIC" and ctx["similarity_score"] is not None:
        h["X-Bifrost-Similarity"] = f"{ctx['similarity_score']:.4f}"
    if stream:
        h.update({"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
    return h


_SECRET_KEY_RE = re.compile(
    r"(?i)(?:^|[_-])(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|"
    r"private[_-]?key|authorization)$"
)


def _redact_json_strings(value: Any, *, _depth: int = 0) -> tuple[Any, int, list[str]]:
    if _depth >= 32:
        if isinstance(value, (str, dict, list)) and value:
            return "[REDACTED_DEPTH_LIMIT]", 1, ["SECRET"]
        return value, 0, []
    if isinstance(value, str):
        res = redact_text(value)
        return res.redacted_text, res.count, res.tags
    if isinstance(value, list):
        total, tags, out = 0, [], []
        for item in value:
            new_item, cnt, item_tags = _redact_json_strings(item, _depth=_depth + 1)
            out.append(new_item)
            total += cnt
            tags.extend(t for t in item_tags if t not in tags)
        return out, total, tags
    if isinstance(value, dict):
        total, tags, out = 0, [], {}
        for k, v in value.items():
            if (
                _SECRET_KEY_RE.search(str(k))
                and isinstance(v, str)
                and v
                and not v.startswith("[REDACTED_")
            ):
                red = redact_text(v)
                if (
                    red.count == 1
                    and red.redacted_text.startswith("[REDACTED_")
                    and red.redacted_text.endswith("]")
                ):
                    out[k] = red.redacted_text
                    total += red.count
                    tags.extend(t for t in red.tags if t not in tags)
                else:
                    out[k] = "[REDACTED_SECRET]"
                    total += 1
                    if "SECRET" not in tags:
                        tags.append("SECRET")
            else:
                new_v, cnt, v_tags = _redact_json_strings(v, _depth=_depth + 1)
                out[k] = new_v
                total += cnt
                tags.extend(t for t in v_tags if t not in tags)
        return out, total, tags
    return value, 0, []


def _redact_fn_args(args: str) -> tuple[str, int, list[str]]:
    try:
        parsed_args = json.loads(args)
    except (ValueError, TypeError):
        parsed_args = None
    if isinstance(parsed_args, (dict, list)):
        clean_args, arg_cnt, arg_tags = _redact_json_strings(parsed_args)
        return json.dumps(clean_args), arg_cnt, arg_tags
    res = redact_text(args)
    return res.redacted_text, res.count, res.tags


def _redact_messages(messages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int, list[str]]:
    out: list[dict[str, Any]] = []
    total, tags = 0, []
    for raw in messages:
        msg, content = dict(raw), raw.get("content")
        name = raw.get("name")
        if isinstance(name, str) and name:
            res = redact_text(name)
            msg["name"], total = res.redacted_text, total + res.count
            tags.extend(t for t in res.tags if t not in tags)
        if isinstance(content, str):
            res = redact_text(content)
            msg["content"], total = res.redacted_text, total + res.count
            tags.extend(t for t in res.tags if t not in tags)
        elif isinstance(content, list):
            parts = []
            for p in content:
                if (
                    isinstance(p, dict)
                    and p.get("type") in {"text", "input_text"}
                    and isinstance(p.get("text"), str)
                ):
                    res = redact_text(p["text"])
                    parts.append({**p, "text": res.redacted_text})
                    total += res.count
                    tags.extend(t for t in res.tags if t not in tags)
                else:
                    parts.append(p)
            msg["content"] = parts
        function_call = raw.get("function_call")
        if isinstance(function_call, dict) and isinstance(function_call.get("arguments"), str):
            clean_str, arg_cnt, arg_tags = _redact_fn_args(function_call["arguments"])
            total += arg_cnt
            tags.extend(t for t in arg_tags if t not in tags)
            msg["function_call"] = {**function_call, "arguments": clean_str}
        tool_calls = raw.get("tool_calls")
        if isinstance(tool_calls, list):
            new_tcs = []
            for tc in tool_calls:
                if isinstance(tc, dict) and isinstance(tc.get("function"), dict):
                    fn = tc["function"]
                    args = fn.get("arguments")
                    if isinstance(args, str):
                        clean_str, arg_cnt, arg_tags = _redact_fn_args(args)
                        total += arg_cnt
                        tags.extend(t for t in arg_tags if t not in tags)
                        new_tcs.append(
                            {**tc, "function": {**fn, "arguments": clean_str}}
                        )
                        continue
                new_tcs.append(tc)
            msg["tool_calls"] = new_tcs
        out.append(msg)
    return out, total, tags


def _stream_completion(trace_id: str, m: StreamMetrics) -> dict[str, Any]:
    return {
        "id": f"chatcmpl-{trace_id[:16]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": m.model_served,
        "choices": [{
            "index": 0,
            "message": {"role": "assistant", "content": "".join(m._output_chunks)},
            "finish_reason": m.finish_reasons[0] if m.finish_reasons else "stop",
        }],
        "usage": {
            "prompt_tokens": m.input_tokens,
            "completion_tokens": m.output_tokens,
            "total_tokens": m.input_tokens + m.output_tokens,
        },
    }


def _http_client(request: Request, *, pinned_ip: str | None) -> Any:
    if pinned_ip is not None:
        # Use HTTP/1.1 for IP-pinned custom URLs so Host never conflicts with HTTP/2 :authority.
        client = getattr(request.app.state, "http1_client", None)
        if client is not None:
            return client
        existing = getattr(request.app.state, "http_client", None)
        if existing is not None and getattr(existing, "_transport", None) is not None:
            return existing
        client = create_http_client(http2=False)
        request.app.state.http1_client = client
        return client
    client = getattr(request.app.state, "http_client", None)
    if client is None:
        client = create_http_client()
        request.app.state.http_client = client
    return client


def _claim_budget_reservation(ctx: dict[str, Any]) -> tuple[str, float] | None:
    if ctx.get("budget_settled"):
        return None
    ctx["budget_settled"] = True
    reservation = ctx.get("budget_reservation")
    ctx["budget_reservation"] = None
    return reservation


async def _settle_budget(
    ctx: dict[str, Any],
    *,
    status_code: int,
    stream_completed: bool,
    cost_actual: float,
    input_tokens: int | None = None,
) -> None:
    reservation = _claim_budget_reservation(ctx)
    if reservation is None:
        return
    res_date, res_amount = reservation
    if status_code >= 400:
        settled = 0.0
    elif not stream_completed:
        settled = res_amount if input_tokens == 0 else cost_actual
    else:
        settled = cost_actual
    task = asyncio.create_task(
        reconcile_daily_budget(
            ctx.get("redis"),
            ctx["tenant_id"],
            res_date,
            res_amount,
            settled,
            key_id=ctx.get("key_id"),
        )
    )
    _PENDING_SETTLE_TASKS.add(task)
    task.add_done_callback(_PENDING_SETTLE_TASKS.discard)
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        pass


def _wrap_live_stream(
    inner: AsyncIterator[bytes],
    ctx: dict[str, Any],
    *,
    status_code: int,
    metrics: StreamMetrics,
) -> AsyncIterator[bytes]:
    async def _gen() -> AsyncIterator[bytes]:
        try:
            async for chunk in inner:
                yield chunk
        finally:
            try:
                await inner.aclose()
            except Exception:
                pass
            if status_code >= 400:
                cost_actual = 0.0
            elif not metrics.completed:
                cost_actual = (
                    _safe_cost(
                        metrics.model_served, metrics.input_tokens, metrics.output_tokens
                    )
                    if metrics.input_tokens > 0
                    else 0.0
                )
            else:
                _, cost_actual = _safe_costs(
                    ctx["model_requested"],
                    metrics.model_served,
                    ctx["tokens_in_orig"],
                    metrics.input_tokens,
                    metrics.output_tokens,
                )
            await _settle_budget(
                ctx,
                status_code=status_code,
                stream_completed=metrics.completed,
                cost_actual=cost_actual,
                input_tokens=metrics.input_tokens,
            )

    return _gen()


async def _finalize_and_persist(
    ctx: dict[str, Any], *, provider: str, model_served: str, status_code: int,
    stream_completed: bool, tokens_in_sent: int, tokens_out: int, ttft_ms: float, total_ms: float,
    finish_reasons: list[str], completion: dict[str, Any] | None = None,
    is_cache_hit: bool = False, cacheable: bool = True,
) -> None:
    if status_code >= 400 or not stream_completed:
        cost_base, cost_actual = 0.0, 0.0
        persisted_in_sent = ctx["tokens_in_orig"]
    else:
        cost_base, cost_actual = _safe_costs(
            ctx["model_requested"], model_served, ctx["tokens_in_orig"], tokens_in_sent, tokens_out
        )
        persisted_in_sent = tokens_in_sent
        if is_cache_hit:
            cost_actual = 0.0
    await _settle_budget(
        ctx,
        status_code=status_code,
        stream_completed=stream_completed,
        cost_actual=cost_actual,
    )
    cache: SemanticCache | None = ctx["cache"]
    if (
        cacheable and not is_cache_hit and not ctx["bypass"] and not ctx["is_anon_byok"]
        and not ctx["upstream_host"] and cache is not None
        and status_code == 200 and stream_completed and completion is not None
    ):
        await cache.store(
            tenant_id=ctx["tenant_id"], model_requested=ctx["model_requested"],
            profile=ctx["profile"], messages=ctx["redacted_messages"], completion=completion,
            model_served=model_served, tokens_out=tokens_out, finish_reasons=finish_reasons,
            mode=ctx["mode"], route_mode=ctx["route_mode"], upstream_host=ctx["upstream_host"],
            vector=ctx["miss_vector"], **ctx["cache_params"],
        )
    await persist_request_telemetry(
        ctx["session_factory"],
        TelemetryRecord(
            trace_id=ctx["trace_id"], tenant_id=ctx["tenant_id"], key_id=ctx.get("key_id"),
            provider=provider,
            model_requested=ctx["model_requested"], model_served=model_served,
            cache_status=ctx["cache_status"], profile=ctx["profile"],
            escalated=bool(ctx.get("escalated", False)),
            similarity_score=ctx["similarity_score"], tokens_in_orig=ctx["tokens_in_orig"],
            tokens_in_sent=persisted_in_sent, tokens_out=tokens_out, cost_baseline_usd=cost_base,
            cost_actual_usd=cost_actual, overhead_ms=ctx["overhead_ms"], ttft_ms=ttft_ms,
            total_ms=total_ms, redaction_count=ctx["redaction_count"],
            finish_reasons=finish_reasons, stage_timings=ctx["stage_timings"],
            diff_payload=ctx["diff_payload"],
            accounting_date=ctx.get("accounting_date"),
        ),
    )


def _stream_bg(
    ctx: dict[str, Any], *, req_start: float, upstream_start: float,
    provider: str, status_code: int, metrics: StreamMetrics,
) -> BackgroundTask:
    async def _run() -> None:
        elapsed_ms = (time.perf_counter() - upstream_start) * 1000
        ctx["stage_timings"]["upstream_ms"] = round(elapsed_ms, 2)
        await _finalize_and_persist(
            ctx, provider=provider, model_served=metrics.model_served, status_code=status_code,
            stream_completed=metrics.completed, tokens_in_sent=metrics.input_tokens,
            tokens_out=metrics.output_tokens, ttft_ms=metrics.ttft_ms,
            total_ms=(time.perf_counter() - req_start) * 1000,
            finish_reasons=metrics.finish_reasons,
            completion=_stream_completion(ctx["trace_id"], metrics) if metrics.cacheable else None,
            cacheable=metrics.cacheable,
        )
    return BackgroundTask(_run)


@router.get("/models")
async def get_models() -> dict[str, Any]:
    return {"object": "list", "data": list_models()}


@router.post("/chat/completions", response_model=None)
async def chat_completions(
    body: ChatCompletionRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    authorization: str | None = Header(default=None),
    x_provider_key: str | None = Header(default=None, alias="X-Provider-Key"),
    x_upstream_url: str | None = Header(default=None, alias="X-Upstream-URL"),
    x_bifrost_profile: str | None = Header(default=None, alias="X-Bifrost-Profile"),
    x_bifrost_cache_bypass: str | None = Header(default=None, alias="X-Bifrost-Cache-Bypass"),
    x_bifrost_route: str | None = Header(default=None, alias="X-Bifrost-Route"),
) -> JSONResponse | StreamingResponse:
    req_start, trace_id = time.perf_counter(), uuid.uuid4().hex
    cfg = request.app.state.settings
    session_factory = getattr(request.app.state, "session_factory", None)
    if session_factory is None:
        raise HTTPException(status_code=503, detail="Database unavailable")
    profile = (x_bifrost_profile or "balanced").strip().lower() or "balanced"
    if profile not in _ALLOWED_PROFILES:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Invalid X-Bifrost-Profile '{profile}'. "
                "Allowed: eco, balanced, quality, aggressive."
            ),
        )
    timings: dict[str, float] = {}

    provider_key = x_provider_key.strip() if x_provider_key and x_provider_key.strip() else None
    if provider_key is not None and not _is_printable_ascii(provider_key):
        raise HTTPException(
            status_code=400,
            detail="Invalid X-Provider-Key header: must contain printable ASCII characters only",
        )
    custom_upstream = x_upstream_url.strip() if x_upstream_url and x_upstream_url.strip() else None
    upstream_host = ""
    if custom_upstream is not None:
        try:
            upstream_host = _extract_upstream_host(custom_upstream)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if provider_key is not None:
        mode = "live"
    elif cfg.SANDBOX_MODE:
        mode = "sandbox"
    else:
        raise HTTPException(
            status_code=400, detail="Missing X-Provider-Key header (sandbox mode is disabled)"
        )
    if match_registered_model(body.model) is None and custom_upstream is None:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown or unsupported model: {body.model}",
        )

    redis_client = getattr(request.app.state, "redis", None)
    t0 = time.perf_counter()
    client_ip = extract_client_ip(request)
    db_spent_usd, key_db_spent_usd, budget_snapshot_date = 0.0, 0.0, None
    async with session_factory() as session:
        auth = await authenticate_api_key(
            authorization, session=session, sandbox_mode=cfg.SANDBOX_MODE
        )
        await check_rate_limit(redis_client, auth, client_ip=client_ip)
        if mode == "live":
            db_spent_usd, budget_snapshot_date = await check_daily_budget(session, auth)
            if auth.key_id:
                key_db_spent_usd = await get_daily_key_spent_usd(
                    session, auth.tenant_id, auth.key_id, budget_snapshot_date
                )
    timings["guard_ms"] = round((time.perf_counter() - t0) * 1000, 2)

    t0 = time.perf_counter()
    tokens_in_orig = await asyncio.to_thread(count_messages_tokens, body.messages, body.model)
    redacted_messages, redaction_count, redaction_tags = await asyncio.to_thread(
        _redact_messages, body.messages
    )
    timings["redact_ms"] = round((time.perf_counter() - t0) * 1000, 2)
    is_anon_byok = auth.is_sandbox and mode == "live"

    stream_opts = getattr(body, "stream_options", None)
    include_usage = isinstance(stream_opts, dict) and bool(stream_opts.get("include_usage"))
    cache: SemanticCache | None = getattr(request.app.state, "cache", None)
    cache_params = {k: getattr(body, k, None) for k in _CACHE_SCOPE_KEYS}
    tools_arg = getattr(body, "tools", None)
    tool_choice_arg = getattr(body, "tool_choice", None)
    functions_arg = getattr(body, "functions", None)
    function_call_arg = getattr(body, "function_call", None)
    bypass = (
        auth.is_sandbox
        or custom_upstream is not None
        or is_anon_byok
        or should_bypass_cache(
            temperature=getattr(body, "temperature", None), n=getattr(body, "n", None),
            tools=tools_arg, tool_choice=tool_choice_arg,
            functions=functions_arg, function_call=function_call_arg,
            bypass_header=x_bifrost_cache_bypass,
        )
    )

    route_mode = (x_bifrost_route or "auto").strip().lower() or "auto"
    t0 = time.perf_counter()
    cache_status, similarity, miss_vector, hit = "BYPASS" if bypass else "MISS", None, None, None
    if not bypass and cache is not None:
        hit = await cache.lookup(
            tenant_id=auth.tenant_id, model_requested=body.model,
            profile=profile, messages=redacted_messages,
            mode=mode, route_mode=route_mode, upstream_host=upstream_host, **cache_params,
        )
        miss_vector = hit.vector
        if hit.status in {"L1_EXACT", "L2_SEMANTIC"} and hit.completion is not None:
            cache_status, similarity = hit.status, hit.similarity_score
    timings["cache_ms"] = round((time.perf_counter() - t0) * 1000, 2)

    ctx: dict[str, Any] = {
        "session_factory": session_factory, "cache": cache, "bypass": bypass, "mode": mode,
        "route_mode": route_mode,
        "redis": redis_client, "budget_reservation": None, "budget_settled": False,
        "accounting_date": budget_snapshot_date,
        "upstream_host": upstream_host, "is_anon_byok": is_anon_byok,
        "trace_id": trace_id, "tenant_id": auth.tenant_id, "key_id": auth.key_id,
        "model_requested": body.model,
        "cache_status": cache_status, "profile": profile, "similarity_score": similarity,
        "tokens_in_orig": tokens_in_orig, "redaction_count": redaction_count,
        "stage_timings": timings, "redacted_messages": redacted_messages,
        "cache_params": cache_params, "miss_vector": miss_vector, "overhead_ms": 0.0,
        "escalated": False, "complexity_score": None,
        "diff_payload": {"redaction_tags": redaction_tags},
    }

    if hit is not None and hit.completion is not None:
        timings.update({"route_ms": 0.0, "compress_ms": 0.0, "upstream_ms": 0.0})
        ctx["overhead_ms"] = (time.perf_counter() - req_start) * 1000
        model_served = hit.model_served or body.model
        provider = "sandbox" if mode == "sandbox" else infer_provider(model_served)
        cost_base, _ = _safe_costs(body.model, model_served, tokens_in_orig, 0, hit.tokens_out)
        ctx["diff_payload"] = {
            "redaction_tags": redaction_tags, "tokens_orig": tokens_in_orig,
            "tokens_sent": 0, "ratio": 0.0,
        }
        persist_kw = dict(
            provider=provider, model_served=model_served, status_code=200, stream_completed=True,
            tokens_in_sent=0, tokens_out=hit.tokens_out, ttft_ms=ctx["overhead_ms"],
            total_ms=ctx["overhead_ms"], finish_reasons=hit.finish_reasons or ["stop"],
            is_cache_hit=True,
        )
        hdr = _headers(ctx, model=model_served, saved_tok=tokens_in_orig, saved_usd=cost_base,
                       stream=body.stream)
        if body.stream:
            return StreamingResponse(
                stream_cached_completion(hit.completion, include_usage=include_usage),
                media_type="text/event-stream", headers=hdr,
                background=BackgroundTask(_finalize_and_persist, ctx, **persist_kw),
            )
        background_tasks.add_task(_finalize_and_persist, ctx, **persist_kw)
        return JSONResponse(status_code=200, content=hit.completion, headers=hdr)

    model_served = body.model
    router_engine: ComplexityRouter | None = getattr(request.app.state, "router", None)
    router_tools = (
        tools_arg
        or functions_arg
        or (tool_choice_arg if tool_choice_arg is not None else None)
        or (function_call_arg if function_call_arg is not None else None)
    )
    t0 = time.perf_counter()
    if router_engine is not None:
        if miss_vector is None and router_engine.needs_embedding(
            model_requested=body.model,
            tools=router_tools,
            route_mode=x_bifrost_route,
            messages=redacted_messages,
        ):
            embedder = getattr(request.app.state, "embedder", None)
            q_text = latest_user_query_text(redacted_messages)
            if embedder is not None and q_text:
                try:
                    miss_vector = await embedder.embed(q_text)
                except Exception as exc:
                    logger.warning("router_embed_failed", error=str(exc))
                    miss_vector = None
                ctx["miss_vector"] = miss_vector
        decision = await router_engine.route(
            miss_vector, redacted_messages, model_requested=body.model,
            profile=profile, tools=router_tools, route_mode=x_bifrost_route,
            token_count=None,
        )
        model_served = decision.model_served
        ctx["escalated"] = decision.escalated
        ctx["complexity_score"] = decision.complexity_score
    timings["route_ms"] = round((time.perf_counter() - t0) * 1000, 2)

    t0 = time.perf_counter()
    comp = await asyncio.to_thread(
        compress_messages, redacted_messages, profile=profile, model=body.model
    )
    timings["compress_ms"] = round((time.perf_counter() - t0) * 1000, 2)
    if is_anon_byok:
        ctx["diff_payload"] = {
            "redaction_tags": redaction_tags,
            "tokens_orig": comp.tokens_in_orig,
            "tokens_sent": comp.tokens_in_sent,
            "ratio": comp.diff_payload["ratio"],
        }
    else:
        ctx["diff_payload"] = {**comp.diff_payload, "redaction_tags": redaction_tags}
    ctx["overhead_ms"] = (time.perf_counter() - req_start) * 1000
    provider = "sandbox" if mode == "sandbox" else infer_provider(model_served)
    max_out_raw = getattr(body, "max_completion_tokens", None)
    if not isinstance(max_out_raw, int) or max_out_raw <= 0:
        max_out_raw = getattr(body, "max_tokens", None)
    est_out = (
        max_out_raw
        if isinstance(max_out_raw, int) and max_out_raw > 0
        else DEFAULT_RESERVE_OUTPUT_TOKENS
    )
    est_cost_usd = _safe_cost(model_served, comp.tokens_in_sent, est_out)

    if mode == "sandbox":
        t0 = time.perf_counter()
        if body.stream:
            m = StreamMetrics(model_served=model_served, input_tokens=comp.tokens_in_sent)
            delay_s = getattr(request.app.state, "sandbox_stream_delay_s", 0.015)
            cb, ca = _safe_costs(
                body.model, model_served, tokens_in_orig, comp.tokens_in_sent, 0
            )
            return StreamingResponse(
                _wrap_live_stream(
                    stream_sandbox_completion(
                        comp.messages, model_served, m, request_start=req_start,
                        include_usage=include_usage, inter_token_delay_s=delay_s,
                    ),
                    ctx, status_code=200, metrics=m,
                ),
                media_type="text/event-stream",
                headers=_headers(ctx, model=model_served, saved_tok=comp.tokens_saved,
                                 saved_usd=max(0.0, cb - ca), stream=True),
                background=_stream_bg(ctx, req_start=req_start, upstream_start=t0,
                                      provider=provider, status_code=200, metrics=m),
            )
        data, in_tok, out_tok = build_sandbox_completion(
            comp.messages, model_served, prompt_tokens=comp.tokens_in_sent
        )
        timings["upstream_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        total_ms = (time.perf_counter() - req_start) * 1000
        cost_base, cost_actual = _safe_costs(
            body.model, model_served, tokens_in_orig, in_tok, out_tok
        )
        background_tasks.add_task(
            _finalize_and_persist, ctx, provider=provider, model_served=model_served,
            status_code=200, stream_completed=True, tokens_in_sent=in_tok, tokens_out=out_tok,
            ttft_ms=total_ms, total_ms=total_ms, finish_reasons=["stop"], completion=data,
        )
        return JSONResponse(
            status_code=200, content=data,
            headers=_headers(ctx, model=model_served, saved_tok=comp.tokens_saved,
                             saved_usd=max(0.0, cost_base - cost_actual)),
        )

    assert provider_key is not None
    if provider == "anthropic" and custom_upstream is None:
        raise HTTPException(
            status_code=400,
            detail=(
                "Native Anthropic /v1/messages is not yet supported in Live BYOK; "
                "provide an OpenAI-compatible X-Upstream-URL (e.g. OpenRouter)."
            ),
        )
    try:
        target_url, pinned_ip = await resolve_live_target(provider, custom_upstream)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        provider, model_served, breaker = await request.app.state.circuit_breakers.acquire_target(
            provider, model_served, upstream_host=upstream_host or None
        )
    except CircuitOpenError as exc:
        raise HTTPException(
            status_code=503, detail=str(exc), headers={"Retry-After": str(exc.retry_after_s)}
        ) from exc

    try:
        reservation = await reserve_daily_budget(
            redis_client,
            auth,
            est_cost_usd,
            db_spent_usd=db_spent_usd,
            key_db_spent_usd=key_db_spent_usd,
            snapshot_date=budget_snapshot_date,
            session_factory=session_factory,
        )
    except asyncio.CancelledError:
        breaker.release_probe_nowait()
        raise
    except BaseException:
        await breaker.release_probe()
        raise
    ctx["budget_reservation"] = reservation
    if reservation is not None:
        ctx["accounting_date"] = reservation[0]
    client = _http_client(request, pinned_ip=pinned_ip)
    payload = {
        **body.model_dump(exclude_none=True),
        "model": model_served,
        "messages": comp.messages,
    }
    t0 = time.perf_counter()

    async def _release_reservation() -> None:
        await _settle_budget(ctx, status_code=500, stream_completed=False, cost_actual=0.0)

    if body.stream:
        m = StreamMetrics(model_served=model_served, input_tokens=comp.tokens_in_sent)
        try:
            status_code, out = await open_live_stream(
                client, breaker, payload=payload, api_key=provider_key, target_url=target_url,
                pinned_ip=pinned_ip, metrics=m, request_start=req_start,
            )
        except UpstreamError as exc:
            await _release_reservation()
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
        except BaseException:
            await _release_reservation()
            raise
        stream_saved_usd = 0.0
        if status_code < 400:
            cb, ca = _safe_costs(
                body.model, model_served, tokens_in_orig, comp.tokens_in_sent, 0
            )
            stream_saved_usd = max(0.0, cb - ca)
        hdr = _headers(ctx, model=model_served, saved_tok=comp.tokens_saved,
                       saved_usd=stream_saved_usd, stream=not isinstance(out, dict))
        if isinstance(out, dict):
            await _release_reservation()
            return JSONResponse(status_code=status_code, content=out, headers=hdr)
        return StreamingResponse(
            _wrap_live_stream(out, ctx, status_code=status_code, metrics=m),
            status_code=status_code, media_type="text/event-stream", headers=hdr,
            background=_stream_bg(ctx, req_start=req_start, upstream_start=t0,
                                  provider=provider, status_code=status_code, metrics=m),
        )

    try:
        status_code, data = await execute_live_json(
            client, breaker, payload=payload, api_key=provider_key,
            target_url=target_url, pinned_ip=pinned_ip,
        )
    except UpstreamError as exc:
        await _release_reservation()
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    except BaseException:
        await _release_reservation()
        raise

    timings["upstream_ms"] = round((time.perf_counter() - t0) * 1000, 2)
    total_ms = (time.perf_counter() - req_start) * 1000
    resp_model = data.get("model") if isinstance(data.get("model"), str) else model_served
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    in_tok = usage.get("prompt_tokens")
    out_tok = usage.get("completion_tokens")
    in_tok = int(in_tok) if isinstance(in_tok, int) else comp.tokens_in_sent
    out_tok = int(out_tok) if isinstance(out_tok, int) else 0
    reasons = [
        c["finish_reason"] for c in data.get("choices", [])
        if isinstance(c, dict) and isinstance(c.get("finish_reason"), str)
    ] or ["stop"]
    saved_usd = 0.0
    if status_code < 400:
        cb, ca = _safe_costs(body.model, resp_model, tokens_in_orig, in_tok, out_tok)
        saved_usd = max(0.0, cb - ca)
    background_tasks.add_task(
        _finalize_and_persist, ctx, provider=provider, model_served=resp_model,
        status_code=status_code, stream_completed=True, tokens_in_sent=in_tok, tokens_out=out_tok,
        ttft_ms=total_ms, total_ms=total_ms, finish_reasons=reasons, completion=data,
    )
    return JSONResponse(
        status_code=status_code, content=data,
        headers=_headers(ctx, model=resp_model, saved_tok=comp.tokens_saved, saved_usd=saved_usd),
    )
