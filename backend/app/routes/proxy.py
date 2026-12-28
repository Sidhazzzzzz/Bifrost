import time
import uuid
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.background import BackgroundTask

from app.pipeline.guard import authenticate_api_key, check_daily_budget, check_rate_limit
from app.pipeline.pricing import (
    calculate_costs,
    count_messages_tokens,
    infer_provider,
    list_models,
)
from app.pipeline.redactor import redact_text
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

BIFROST_EXPOSED_HEADERS = [
    "X-Bifrost-Trace-Id",
    "X-Bifrost-Mode",
    "X-Bifrost-Cache",
    "X-Bifrost-Model-Served",
    "X-Bifrost-Tokens-Saved",
    "X-Bifrost-Cost-Saved-Usd",
    "X-Bifrost-Overhead-Ms",
    "X-Bifrost-Redactions",
]


class ChatCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: str
    messages: list[dict[str, Any]] = Field(min_length=1)
    stream: bool = False


def _bifrost_headers(
    *,
    trace_id: str,
    mode: str,
    cache_status: str,
    model_served: str,
    tokens_saved: int,
    cost_saved_usd: float,
    overhead_ms: float,
    redaction_count: int,
) -> dict[str, str]:
    return {
        "X-Bifrost-Trace-Id": trace_id,
        "X-Bifrost-Mode": mode,
        "X-Bifrost-Cache": cache_status,
        "X-Bifrost-Model-Served": model_served,
        "X-Bifrost-Tokens-Saved": str(tokens_saved),
        "X-Bifrost-Cost-Saved-Usd": f"{cost_saved_usd:.6f}",
        "X-Bifrost-Overhead-Ms": f"{overhead_ms:.2f}",
        "X-Bifrost-Redactions": str(redaction_count),
    }


def _redact_messages(messages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int, list[str]]:
    redacted: list[dict[str, Any]] = []
    total_count = 0
    tags: list[str] = []

    for message in messages:
        msg = dict(message)
        content = msg.get("content")
        if isinstance(content, str):
            res = redact_text(content)
            msg["content"] = res.redacted_text
            total_count += res.count
            for tag in res.tags:
                if tag not in tags:
                    tags.append(tag)
        elif isinstance(content, list):
            new_parts = []
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    text_val = part.get("text")
                    if isinstance(text_val, str):
                        res = redact_text(text_val)
                        new_part = dict(part)
                        new_part["text"] = res.redacted_text
                        new_parts.append(new_part)
                        total_count += res.count
                        for tag in res.tags:
                            if tag not in tags:
                                tags.append(tag)
                        continue
                new_parts.append(part)
            msg["content"] = new_parts
        redacted.append(msg)

    return redacted, total_count, tags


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
) -> JSONResponse | StreamingResponse:
    req_start = time.perf_counter()
    trace_id = uuid.uuid4().hex
    cfg = request.app.state.settings
    session_factory = getattr(request.app.state, "session_factory", None)
    if session_factory is None:
        raise HTTPException(status_code=503, detail="Database unavailable")

    stage_timings: dict[str, float] = {}

    # 1-3. Virtual key / sandbox auth -> Redis RPM rate limit -> daily budget cap.
    t0 = time.perf_counter()
    async with session_factory() as session:
        auth = await authenticate_api_key(
            authorization,
            session=session,
            sandbox_mode=cfg.SANDBOX_MODE,
        )
        stage_timings["auth_ms"] = round((time.perf_counter() - t0) * 1000, 2)

        t1 = time.perf_counter()
        await check_rate_limit(getattr(request.app.state, "redis", None), auth)
        stage_timings["rate_limit_ms"] = round((time.perf_counter() - t1) * 1000, 2)

        t2 = time.perf_counter()
        await check_daily_budget(session, auth)
        stage_timings["budget_ms"] = round((time.perf_counter() - t2) * 1000, 2)

    # 4. PII / secret redaction on message contents before upstream dispatch.
    t3 = time.perf_counter()
    tokens_in_orig = count_messages_tokens(body.messages, body.model)
    redacted_messages, redaction_count, redaction_tags = _redact_messages(body.messages)
    stage_timings["redact_ms"] = round((time.perf_counter() - t3) * 1000, 2)

    # Phase 2 hooks: semantic cache lookup, prompt compression, adaptive routing.
    cache_status = "MISS"
    tokens_in_sent = count_messages_tokens(redacted_messages, body.model)
    tokens_saved = 0
    model_served = body.model
    provider = infer_provider(body.model)
    profile = "default"
    escalated = False

    provider_key = x_provider_key.strip() if x_provider_key and x_provider_key.strip() else None
    if provider_key is not None:
        mode = "live"
    elif cfg.SANDBOX_MODE:
        mode = "sandbox"
    else:
        raise HTTPException(
            status_code=400,
            detail="Missing X-Provider-Key header (sandbox mode is disabled)",
        )

    overhead_ms = (time.perf_counter() - req_start) * 1000

    # --- Sandbox mode ($0 spend deterministic mock) ---
    if mode == "sandbox":
        provider = "sandbox"
        if body.stream:
            metrics = StreamMetrics(model_served=model_served, input_tokens=tokens_in_sent)
            stream_opts = getattr(body, "stream_options", None)
            include_usage = isinstance(stream_opts, dict) and bool(
                stream_opts.get("include_usage")
            )
            delay_s = getattr(request.app.state, "sandbox_stream_delay_s", 0.015)

            async def _sandbox_bg() -> None:
                total_ms = (time.perf_counter() - req_start) * 1000
                cost_base, cost_actual = calculate_costs(
                    body.model,
                    metrics.model_served,
                    tokens_in_orig,
                    metrics.input_tokens,
                    metrics.output_tokens,
                )
                await persist_request_telemetry(
                    session_factory,
                    TelemetryRecord(
                        trace_id=trace_id,
                        tenant_id=auth.tenant_id,
                        provider=provider,
                        model_requested=body.model,
                        model_served=metrics.model_served,
                        cache_status=cache_status,
                        profile=profile,
                        escalated=escalated,
                        tokens_in_orig=tokens_in_orig,
                        tokens_in_sent=metrics.input_tokens,
                        tokens_out=metrics.output_tokens,
                        cost_baseline_usd=cost_base,
                        cost_actual_usd=cost_actual,
                        overhead_ms=overhead_ms,
                        ttft_ms=metrics.ttft_ms,
                        total_ms=total_ms,
                        redaction_count=redaction_count,
                        finish_reasons=metrics.finish_reasons,
                        stage_timings=stage_timings,
                        diff_payload={"redaction_tags": redaction_tags},
                    ),
                )

            headers = _bifrost_headers(
                trace_id=trace_id,
                mode=mode,
                cache_status=cache_status,
                model_served=model_served,
                tokens_saved=tokens_saved,
                cost_saved_usd=0.0,
                overhead_ms=overhead_ms,
                redaction_count=redaction_count,
            )
            headers["Cache-Control"] = "no-cache"
            headers["X-Accel-Buffering"] = "no"
            return StreamingResponse(
                stream_sandbox_completion(
                    redacted_messages,
                    model_served,
                    metrics,
                    request_start=req_start,
                    include_usage=include_usage,
                    inter_token_delay_s=delay_s,
                ),
                media_type="text/event-stream",
                headers=headers,
                background=BackgroundTask(_sandbox_bg),
            )

        completion, in_tokens, out_tokens = build_sandbox_completion(
            redacted_messages,
            model_served,
            prompt_tokens=tokens_in_sent,
        )
        total_ms = (time.perf_counter() - req_start) * 1000
        cost_base, cost_actual = calculate_costs(
            body.model, model_served, tokens_in_orig, in_tokens, out_tokens
        )
        cost_saved = max(0.0, cost_base - cost_actual)
        background_tasks.add_task(
            persist_request_telemetry,
            session_factory,
            TelemetryRecord(
                trace_id=trace_id,
                tenant_id=auth.tenant_id,
                provider=provider,
                model_requested=body.model,
                model_served=model_served,
                cache_status=cache_status,
                profile=profile,
                escalated=escalated,
                tokens_in_orig=tokens_in_orig,
                tokens_in_sent=in_tokens,
                tokens_out=out_tokens,
                cost_baseline_usd=cost_base,
                cost_actual_usd=cost_actual,
                overhead_ms=overhead_ms,
                ttft_ms=total_ms,
                total_ms=total_ms,
                redaction_count=redaction_count,
                finish_reasons=["stop"],
                stage_timings=stage_timings,
                diff_payload={"redaction_tags": redaction_tags},
            ),
        )
        return JSONResponse(
            status_code=200,
            content=completion,
            headers=_bifrost_headers(
                trace_id=trace_id,
                mode=mode,
                cache_status=cache_status,
                model_served=model_served,
                tokens_saved=tokens_saved,
                cost_saved_usd=cost_saved,
                overhead_ms=overhead_ms,
                redaction_count=redaction_count,
            ),
        )

    # --- Live BYOK mode ---
    assert provider_key is not None
    breakers = request.app.state.circuit_breakers
    http_client = getattr(request.app.state, "http_client", None)
    if http_client is None:
        http_client = create_http_client()
        request.app.state.http_client = http_client

    try:
        provider, model_served, breaker = await breakers.acquire_target(provider, body.model)
    except CircuitOpenError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
            headers={"Retry-After": str(exc.retry_after_s)},
        ) from exc

    try:
        target_url, pinned_ip = await resolve_live_target(provider, x_upstream_url)
    except ValueError as exc:
        # Configuration/SSRF rejection is a client error, not an upstream outage.
        await breaker.record_success()
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    upstream_payload = body.model_dump(exclude_none=True)
    upstream_payload["model"] = model_served
    upstream_payload["messages"] = redacted_messages

    if body.stream:
        metrics = StreamMetrics(model_served=model_served, input_tokens=tokens_in_sent)
        try:
            status_code, stream_or_err = await open_live_stream(
                http_client,
                breaker,
                payload=upstream_payload,
                api_key=provider_key,
                target_url=target_url,
                pinned_ip=pinned_ip,
                metrics=metrics,
                request_start=req_start,
            )
        except UpstreamError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

        headers = _bifrost_headers(
            trace_id=trace_id,
            mode=mode,
            cache_status=cache_status,
            model_served=model_served,
            tokens_saved=tokens_saved,
            cost_saved_usd=0.0,
            overhead_ms=overhead_ms,
            redaction_count=redaction_count,
        )
        if isinstance(stream_or_err, dict):
            return JSONResponse(status_code=status_code, content=stream_or_err, headers=headers)

        async def _live_bg() -> None:
            total_ms = (time.perf_counter() - req_start) * 1000
            cost_base, cost_actual = calculate_costs(
                body.model,
                metrics.model_served,
                tokens_in_orig,
                metrics.input_tokens,
                metrics.output_tokens,
            )
            await persist_request_telemetry(
                session_factory,
                TelemetryRecord(
                    trace_id=trace_id,
                    tenant_id=auth.tenant_id,
                    provider=provider,
                    model_requested=body.model,
                    model_served=metrics.model_served,
                    cache_status=cache_status,
                    profile=profile,
                    escalated=escalated,
                    tokens_in_orig=tokens_in_orig,
                    tokens_in_sent=metrics.input_tokens,
                    tokens_out=metrics.output_tokens,
                    cost_baseline_usd=cost_base,
                    cost_actual_usd=cost_actual,
                    overhead_ms=overhead_ms,
                    ttft_ms=metrics.ttft_ms,
                    total_ms=total_ms,
                    redaction_count=redaction_count,
                    finish_reasons=metrics.finish_reasons,
                    stage_timings=stage_timings,
                    diff_payload={"redaction_tags": redaction_tags},
                ),
            )

        headers["Cache-Control"] = "no-cache"
        headers["X-Accel-Buffering"] = "no"
        return StreamingResponse(
            stream_or_err,
            status_code=status_code,
            media_type="text/event-stream",
            headers=headers,
            background=BackgroundTask(_live_bg),
        )

    try:
        status_code, data = await execute_live_json(
            http_client,
            breaker,
            payload=upstream_payload,
            api_key=provider_key,
            target_url=target_url,
            pinned_ip=pinned_ip,
        )
    except UpstreamError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    total_ms = (time.perf_counter() - req_start) * 1000
    resp_model = data.get("model") if isinstance(data.get("model"), str) else model_served
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    in_tokens = usage.get("prompt_tokens")
    out_tokens = usage.get("completion_tokens")
    in_tok = int(in_tokens) if isinstance(in_tokens, int) else tokens_in_sent
    out_tok = int(out_tokens) if isinstance(out_tokens, int) else 0
    finish_reasons = [
        c["finish_reason"]
        for c in data.get("choices", [])
        if isinstance(c, dict) and isinstance(c.get("finish_reason"), str)
    ] or ["stop"]
    cost_base, cost_actual = calculate_costs(
        body.model, resp_model, tokens_in_orig, in_tok, out_tok
    )
    cost_saved = max(0.0, cost_base - cost_actual)

    background_tasks.add_task(
        persist_request_telemetry,
        session_factory,
        TelemetryRecord(
            trace_id=trace_id,
            tenant_id=auth.tenant_id,
            provider=provider,
            model_requested=body.model,
            model_served=resp_model,
            cache_status=cache_status,
            profile=profile,
            escalated=escalated,
            tokens_in_orig=tokens_in_orig,
            tokens_in_sent=in_tok,
            tokens_out=out_tok,
            cost_baseline_usd=cost_base,
            cost_actual_usd=cost_actual,
            overhead_ms=overhead_ms,
            ttft_ms=total_ms,
            total_ms=total_ms,
            redaction_count=redaction_count,
            finish_reasons=finish_reasons,
            stage_timings=stage_timings,
            diff_payload={"redaction_tags": redaction_tags},
        ),
    )

    return JSONResponse(
        status_code=status_code,
        content=data,
        headers=_bifrost_headers(
            trace_id=trace_id,
            mode=mode,
            cache_status=cache_status,
            model_served=resp_model,
            tokens_saved=tokens_saved,
            cost_saved_usd=cost_saved,
            overhead_ms=overhead_ms,
            redaction_count=redaction_count,
        ),
    )
