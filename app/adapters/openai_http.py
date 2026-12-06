"""Minimal OpenAI-compatible chat client used only after explicit confirmation.

No provider SDK is required.  The client is deliberately bounded: a caller
sets a socket timeout and an output-token ceiling, and responses larger than
1 MiB are rejected.  CI exercises it against a local synthetic HTTP server.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

MAX_RESPONSE_BYTES = 1_048_576


class ModelError(RuntimeError):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ModelError(f"模型端点返回 HTTP {code} 重定向，已拒绝跟随以保护 API Key")


@dataclass(frozen=True)
class ModelResult:
    content: str
    input_tokens: int
    output_tokens: int
    latency_ms: int


def endpoint(base_url: str) -> str:
    base = base_url.strip().rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def complete(
    *,
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict[str, str]],
    max_tokens: int,
    timeout: float,
) -> ModelResult:
    body = json.dumps(
        {
            "model": model,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": max_tokens,
            "stream": False,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        endpoint(base_url),
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "upgrade-path/0.3",
        },
    )
    started = time.monotonic()
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        detail = exc.read(600).decode("utf-8", "replace")
        raise ModelError(f"模型端点返回 HTTP {exc.code}：{detail}") from exc
    except TimeoutError as exc:
        raise ModelError(f"模型调用超时（{timeout:g}s）") from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        if "timed out" in str(reason).lower():
            raise ModelError(f"模型调用超时（{timeout:g}s）") from exc
        raise ModelError(f"模型连接失败：{reason}") from exc
    latency_ms = int((time.monotonic() - started) * 1000)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ModelError("模型响应超过 1 MiB 上限")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ModelError("模型响应不是有效 JSON") from exc
    choices = payload.get("choices") or []
    if not choices:
        raise ModelError("模型响应缺少 choices")
    content = choices[0].get("message", {}).get("content", "")
    if not isinstance(content, str) or not content.strip():
        raise ModelError("模型响应缺少文本内容")
    usage = payload.get("usage") or {}
    input_tokens = int(usage.get("prompt_tokens") or 0)
    output_tokens = int(usage.get("completion_tokens") or 0)
    return ModelResult(
        content=content.strip(),
        input_tokens=max(0, input_tokens),
        output_tokens=max(0, output_tokens),
        latency_ms=latency_ms,
    )


class OpenAICompatibleClient:
    """Adapter implementing the model port for OpenAI-compatible chat APIs."""

    def complete(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        messages: list[dict[str, str]],
        max_tokens: int,
        timeout: float,
    ) -> ModelResult:
        return complete(
            base_url=base_url,
            api_key=api_key,
            model=model,
            messages=messages,
            max_tokens=max_tokens,
            timeout=timeout,
        )
