import json

import httpx
import pytest
from sqlalchemy import func, select

from app.config import settings
from app.models import Build, Chunk, Message
from app.providers import ProviderError

PROFILE = {"id": "core14", "version": "1.4", "extensions": [], "resolved_extensions": []}
MANIFEST = {
    "profiles": [PROFILE],
    "default_profile": "core14",
    "sources": {"spec": "a" * 40, "guide": "b" * 40},
}


def chunks():
    return [
        {
            "profile": "core14",
            "source": "spec",
            "title": "Synchronization",
            "text": f"vkCmdPipelineBarrier2 synchronization execution dependency {i}",
            "metadata": {
                "identifiers": ["vkCmdPipelineBarrier2"],
                "commit": "a" * 40,
                "path": "chapters/synchronization.adoc",
                "anchor": "sync",
                "conditions": {"version": "1.4", "extensions": []},
            },
        }
        for i in range(3)
    ]


class FakeProvider:
    calls = 0
    fail = False
    output = "【规范要求】根据提供的证据解释同步。 [1]"
    inputs = []

    def __init__(self, config):
        pass

    def require(self, kind):
        pass

    async def embed(self, texts):
        FakeProvider.calls += 1
        FakeProvider.inputs.append(texts)
        if FakeProvider.fail:
            raise ProviderError("模拟向量失败")
        return [[1.0, 0.1, 0.1] for _ in texts], {"total_tokens": len(texts)}

    async def generate(self, messages):
        yield {"delta": FakeProvider.output}
        yield {"usage": {"total_tokens": 30}}


@pytest.fixture
def providers(monkeypatch):
    FakeProvider.calls = 0
    FakeProvider.fail = False
    FakeProvider.output = "【规范要求】根据提供的证据解释同步。 [1]"
    FakeProvider.inputs = []
    for module in ["app.cli", "app.retrieval", "app.answers"]:
        monkeypatch.setattr(module + ".Provider", FakeProvider)
    return FakeProvider


async def test_import_resume_atomic_switch_cache_and_pgvector_search(database, providers):
    from app.cli import import_chunks
    from app.retrieval import retrieve

    await import_chunks(MANIFEST, chunks(), batch_size=1, max_batches=1)
    async with database() as db:
        assert await db.scalar(select(func.count()).select_from(Chunk)) == 1
        assert not await db.scalar(select(Build).where(Build.active.is_(True)))
    await import_chunks(MANIFEST, chunks(), batch_size=1, max_batches=0)
    calls = providers.calls
    async with database() as db:
        old = await db.scalar(select(Build).where(Build.active.is_(True)))
        old_id = old.id
        evidence, details = await retrieve(db, settings(), "vkCmdPipelineBarrier2", "1.4", [])
        assert evidence and details["profile"]["version"] == "1.4"
        assert "vkCmdPipelineBarrier2" in evidence[0]["text"]
    await import_chunks(MANIFEST, chunks(), batch_size=1, max_batches=0)
    assert providers.calls == calls + 1  # only query embedding, no repeated document calls
    providers.fail = True
    updated = chunks() + [{**chunks()[0], "text": "new content requiring embedding"}]
    with pytest.raises(ProviderError):
        await import_chunks({**MANIFEST, "content_digest": "changed"}, updated, 10, 0)
    async with database() as db:
        assert (await db.scalar(select(Build).where(Build.active.is_(True)))).id == old_id


async def test_api_answer_history_regeneration_invalid_citations_and_delete(database, providers):
    from app.cli import import_chunks
    from app.main import app

    await import_chunks(MANIFEST, chunks(), 10, 0)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        assert (await client.get("/api/health")).status_code == 200
        status = (await client.get("/api/status")).json()
        assert "test-only" not in json.dumps(status)
        conversation = (
            await client.post("/api/conversations", json={"target_version": "1.4"})
        ).json()
        id = conversation["id"]
        response = await client.post(
            f"/api/conversations/{id}/messages", json={"content": "vkCmdPipelineBarrier2"}
        )
        assert "event: done" in response.text and '"status": "complete"' in response.text
        messages = (await client.get(f"/api/conversations/{id}/messages")).json()
        assert [m["role"] for m in messages] == ["user", "assistant"]
        assert messages[1]["evidence"][0]["commit"] == "a" * 40
        providers.output = "坏引用 [999]"
        response = await client.post(f"/api/conversations/{id}/regenerate/{messages[0]['id']}")
        assert '"status": "citation_failed"' in response.text
        messages2 = (await client.get(f"/api/conversations/{id}/messages")).json()
        assert len(messages2) == 3 and messages2[1]["status"] == "complete"
        providers.output = "后续解释 [1]"
        response = await client.post(
            f"/api/conversations/{id}/messages", json={"content": "那两个 queue 呢？"}
        )
        assert '"status": "complete"' in response.text
        assert "vkCmdPipelineBarrier2" in providers.inputs[-1][0]
        assert "两个 queue" in providers.inputs[-1][0]
        assert (await client.delete(f"/api/conversations/{id}")).status_code == 204
        async with database() as db:
            assert await db.scalar(select(func.count()).select_from(Message)) == 0


async def test_environment_mismatch_is_not_an_api_failure(database, providers):
    from app.cli import import_chunks
    from app.main import app

    await import_chunks(MANIFEST, chunks(), 10, 0)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        id = (await client.post("/api/conversations", json={"target_version": "1.2"})).json()["id"]
        response = await client.post(
            f"/api/conversations/{id}/messages", json={"content": "解释同步"}
        )
        assert '"status": "needs_information"' in response.text
        assert providers.calls == 1  # document import only, no query/generation request


async def test_multiple_identifiers_retain_destruction_rule_and_query_intent(database, providers):
    from app.cli import import_chunks
    from app.retrieval import retrieve

    corpus = [
        {
            **chunks()[0],
            "text": f"vkQueueSubmit submission mention {i}",
            "metadata": {**chunks()[0]["metadata"], "identifiers": ["vkQueueSubmit"]},
        }
        for i in range(35)
    ]
    corpus.append(
        {
            **chunks()[0],
            "title": "Buffer destruction",
            "text": "vkDestroyBuffer VUID-vkDestroyBuffer-buffer-00922 submitted commands must complete",
            "metadata": {**chunks()[0]["metadata"], "identifiers": ["vkDestroyBuffer"]},
        }
    )
    await import_chunks(MANIFEST, corpus, 12, 0)
    async with database() as db:
        evidence, _ = await retrieve(
            db,
            settings(),
            "提交后可以销毁吗？ vkQueueSubmit vkDestroyBuffer\n```cpp\nopaque_code();\n```",
            "1.4",
            [],
        )
    assert any("00922" in item["text"] for item in evidence)
    assert "提交后可以销毁吗" in providers.inputs[-1][0]
    assert "opaque_code" not in providers.inputs[-1][0]


async def test_rich_evidence_enrichment_preserves_vectors_and_rejects_mismatch(database, providers):
    from app.cli import enrich_chunks, import_chunks

    corpus = chunks()
    await import_chunks(MANIFEST, corpus, 12, 0)
    calls = providers.calls
    enriched = [
        {**c, "metadata": {**c["metadata"], "rich_html": "<p>Original <code>code</code></p>"}}
        for c in corpus
    ]
    await enrich_chunks(MANIFEST, enriched)
    assert providers.calls == calls
    async with database() as db:
        row = await db.scalar(select(Chunk).order_by(Chunk.ordinal))
        assert "<code>" in row.metadata_["rich_html"]
        assert row.text == corpus[0]["text"]
        assert list(row.embedding) == pytest.approx([1, 0.1, 0.1])
    enriched[0] = {**enriched[0], "text": "different evidence"}
    with pytest.raises(ValueError, match="Evidence differs"):
        await enrich_chunks(MANIFEST, enriched)


async def test_cancel_and_restart_states(database, providers):
    from app.answers import answer_stream
    from app.cli import import_chunks
    from app.main import app
    from app.models import Conversation

    await import_chunks(MANIFEST, chunks(), 10, 0)
    async with database() as db:
        conversation = Conversation(target_version="1.4")
        db.add(conversation)
        await db.flush()
        user = Message(
            conversation_id=conversation.id, role="user", content="vkCmdPipelineBarrier2"
        )
        db.add(user)
        await db.flush()
        answer = Message(
            conversation_id=conversation.id,
            role="assistant",
            parent_id=user.id,
            status="retrieving",
            cancel_requested=True,
        )
        db.add(answer)
        await db.commit()
    result = [part async for part in answer_stream(conversation.id, answer.id, user.id)]
    assert '"status": "cancelled"' in "".join(result)
    async with database() as db:
        saved = await db.get(Message, answer.id)
        assert saved.status == "cancelled"
        saved.status = "generating"
        await db.commit()
    async with app.router.lifespan_context(app):
        async with database() as db:
            assert (await db.get(Message, answer.id)).status == "interrupted"
