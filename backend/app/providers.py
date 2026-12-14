import asyncio
import json
import math
from collections.abc import AsyncIterator

import httpx

from app.config import Settings


class ProviderError(Exception):
    """A safe error. Never include a remote response body or credentials."""


class Provider:
    def __init__(self, config: Settings, transport=None):
        self.config = config
        self.transport = transport

    def client(self, kind: str):
        return httpx.AsyncClient(
            base_url=getattr(self.config, f"{kind}_base_url").rstrip("/") + "/",
            headers={
                "Authorization": "Bearer "
                + getattr(self.config, f"{kind}_api_key").get_secret_value()
            },
            timeout=httpx.Timeout(self.config.api_timeout_seconds),
            transport=self.transport,
        )

    def require(self, kind: str):
        if not self.config.configured(kind):
            raise ProviderError(
                "请先在后端配置" + ("生成" if kind == "generation" else "向量") + "模型服务。"
            )

    async def embed(self, texts: list[str]) -> tuple[list[list[float]], dict]:
        self.require("embedding")
        payload = {"model": self.config.embedding_model, "input": texts, "encoding_format": "float"}
        if self.config.embedding_send_dimensions:
            payload["dimensions"] = self.config.embedding_dimensions
        async with self.client("embedding") as client:
            for attempt in range(self.config.api_retries + 1):
                try:
                    response = await client.post("embeddings", json=payload)
                    response.raise_for_status()
                    body = response.json()
                    data = sorted(body["data"], key=lambda item: item["index"])
                    if [item["index"] for item in data] != list(range(len(texts))):
                        raise ValueError("Embedding index mismatch")
                    vectors = [item["embedding"] for item in data]
                    for vector in vectors:
                        if (
                            len(vector) != self.config.embedding_dimensions
                            or not all(
                                isinstance(x, (int, float)) and math.isfinite(x) for x in vector
                            )
                            or not any(vector)
                        ):
                            raise ValueError("Invalid embedding")
                    return vectors, body.get("usage", {})
                except (httpx.TimeoutException, httpx.TransportError):
                    if attempt == self.config.api_retries:
                        raise ProviderError("向量服务连接失败或超时，请稍后重试。") from None
                except httpx.HTTPStatusError as exc:
                    code = exc.response.status_code
                    if code not in (429, 500, 502, 503, 504) or attempt == self.config.api_retries:
                        raise ProviderError(f"向量服务请求失败（HTTP {code}）。") from None
                except (KeyError, ValueError, TypeError):
                    raise ProviderError("向量服务返回的格式、维度或数值不正确。") from None
                await asyncio.sleep(min(2**attempt, 8))
        raise ProviderError("向量服务不可用。")

    async def generate(self, messages: list[dict]) -> AsyncIterator[dict]:
        self.require("generation")
        payload = {
            "model": self.config.generation_model,
            "messages": messages,
            "stream": True,
            self.config.generation_token_field: self.config.max_output_tokens,
        }
        if self.config.generation_include_usage:
            payload["stream_options"] = {"include_usage": True}
        if self.config.generation_thinking != "omit":
            payload["thinking"] = {"type": self.config.generation_thinking}
        # Retry only before streaming begins. Replaying a partial answer duplicates output.
        async with self.client("generation") as client:
            for attempt in range(self.config.api_retries + 1):
                started = False
                finished = False
                try:
                    async with client.stream("POST", "chat/completions", json=payload) as response:
                        response.raise_for_status()
                        async for line in response.aiter_lines():
                            if not line.startswith("data:"):
                                continue
                            raw = line[5:].strip()
                            if raw == "[DONE]":
                                if not finished:
                                    raise ProviderError("模型流未包含完成标记，回答未完成。")
                                return
                            data = json.loads(raw)
                            if data.get("error"):
                                raise ProviderError("模型服务在生成过程中返回错误。")
                            if data.get("usage"):
                                yield {"usage": data["usage"]}
                            for choice in data.get("choices", []):
                                delta = choice.get("delta", {}).get("content")
                                if delta:
                                    if not isinstance(delta, str):
                                        raise ValueError("Invalid content")
                                    started = True
                                    yield {"delta": delta}
                                reason = choice.get("finish_reason")
                                if reason:
                                    if reason != "stop":
                                        raise ProviderError(
                                            "回答因输出限制或服务策略提前结束，请调整问题后重试。"
                                        )
                                    finished = True
                        if finished:
                            return
                        raise ProviderError("模型连接提前关闭，回答未完成。")
                except (httpx.TimeoutException, httpx.TransportError):
                    if started or attempt == self.config.api_retries:
                        raise ProviderError("生成服务连接中断或超时，回答未完成。") from None
                except httpx.HTTPStatusError as exc:
                    code = exc.response.status_code
                    if (
                        started
                        or code not in (429, 500, 502, 503, 504)
                        or attempt == self.config.api_retries
                    ):
                        raise ProviderError(f"生成服务请求失败（HTTP {code}）。") from None
                except (ValueError, KeyError, TypeError):
                    raise ProviderError("生成服务返回了无法解析的响应。") from None
                await asyncio.sleep(min(2**attempt, 8))


def model_identity(config: Settings) -> str:
    # Never put a key into the identity or persist it in an import manifest.
    return f"{config.embedding_base_url.rstrip('/')}|{config.embedding_model}|{config.embedding_dimensions}"
