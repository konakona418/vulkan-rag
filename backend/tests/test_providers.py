import httpx
import pytest

from app.config import Settings
from app.providers import Provider, ProviderError


def config(**overrides):
    return Settings(
        _env_file=None,
        generation_base_url="https://example.test/v1",
        generation_api_key="secret-key",
        generation_model="test",
        embedding_base_url="https://example.test/v1",
        embedding_api_key="secret-key",
        embedding_model="test",
        embedding_dimensions=3,
        api_retries=0,
        **overrides,
    )


async def test_embeddings_are_reordered_and_validated():
    def handler(request):
        assert request.url.path == "/v1/embeddings"
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [0, 1, 0]},
                    {"index": 0, "embedding": [1, 0, 0]},
                ],
                "usage": {"total_tokens": 2},
            },
        )

    vectors, usage = await Provider(config(), httpx.MockTransport(handler)).embed(["a", "b"])
    assert vectors == [[1, 0, 0], [0, 1, 0]]
    assert usage["total_tokens"] == 2


@pytest.mark.parametrize(
    "data",
    [
        [{"index": 0, "embedding": [1, 0]}],
        [{"index": 4, "embedding": [1, 0, 0]}],
        [{"index": 0, "embedding": [0, 0, 0]}],
    ],
)
async def test_bad_embeddings_are_rejected(data):
    with pytest.raises(ProviderError, match="格式"):
        await Provider(
            config(), httpx.MockTransport(lambda r: httpx.Response(200, json={"data": data}))
        ).embed(["a"])


async def test_stream_and_usage():
    response = (
        'data: {"choices":[{"delta":{"content":"回答 [1]"},"finish_reason":null}]}\n\n'
        'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
        'data: {"choices":[],"usage":{"total_tokens":12}}\n\n'
        "data: [DONE]\n\n"
    )
    transport = httpx.MockTransport(lambda r: httpx.Response(200, text=response))
    items = [item async for item in Provider(config(), transport).generate([])]
    assert items == [{"delta": "回答 [1]"}, {"usage": {"total_tokens": 12}}]


@pytest.mark.parametrize(
    "response",
    [
        'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n',
        'data: {"choices":[{"delta":{},"finish_reason":"length"}]}\n\ndata: [DONE]\n\n',
        "data: [DONE]\n\n",
    ],
)
async def test_truncated_stream_is_not_complete(response):
    transport = httpx.MockTransport(lambda r: httpx.Response(200, text=response))
    with pytest.raises(ProviderError):
        _ = [item async for item in Provider(config(), transport).generate([])]


async def test_remote_errors_do_not_leak_body_or_key():
    transport = httpx.MockTransport(lambda r: httpx.Response(401, text="secret-key private code"))
    with pytest.raises(ProviderError) as exc:
        await Provider(config(), transport).embed(["private code"])
    assert "401" in str(exc.value)
    assert "secret-key" not in str(exc.value)
    assert "private code" not in str(exc.value)


async def test_deepseek_fields_and_qwen_dimensions_are_configurable():
    import json

    cfg = config(
        generation_token_field="max_tokens",
        generation_thinking="disabled",
        embedding_send_dimensions=True,
    )
    seen = []

    def handler(request):
        payload = json.loads(request.content)
        seen.append(payload)
        if request.url.path.endswith("/embeddings"):
            return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1, 0, 0]}]})
        return httpx.Response(
            200,
            text='data: {"choices":[{"delta":{"content":"text"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n',
        )

    provider = Provider(cfg, httpx.MockTransport(handler))
    await provider.embed(["test"])
    _ = [item async for item in provider.generate([])]
    assert seen[0]["dimensions"] == 3
    assert seen[1]["thinking"] == {"type": "disabled"}
    assert seen[1]["max_tokens"] == cfg.max_output_tokens
    assert "max_completion_tokens" not in seen[1]
