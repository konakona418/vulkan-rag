import re

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models import Build, Chunk
from app.providers import Provider, model_identity

IDENTIFIERS = re.compile(r"\b(?:VUID-[\w-]+|vk[A-Z]\w*|Vk[A-Z]\w*|VK_[A-Za-z0-9_]+)\b")


class KnowledgeError(Exception):
    pass


def select_profile(manifest: dict, version: str, extensions: list[str]) -> dict:
    profiles = manifest.get("profiles", [])
    if not version and extensions:
        raise KnowledgeError("请先设置目标 Vulkan 版本，以便判断扩展规则的适用条件。")
    if not version:
        profile = next((p for p in profiles if p["id"] == manifest.get("default_profile")), None)
    else:
        profile = next(
            (
                p
                for p in profiles
                if p["version"] == version
                and sorted(p["extensions"]) == sorted(extensions)
                and not p.get("reference_only")
            ),
            None,
        )
    if not profile:
        raise KnowledgeError(
            "当前知识库没有与会话目标版本及扩展集合匹配的规范变体。请导入匹配资料，或调整会话设置；不能据其他变体保证结论适用。"
        )
    return profile


async def retrieve(
    db: AsyncSession, config: Settings, question: str, version: str, extensions: list[str]
) -> tuple[list[dict], dict]:
    build = await db.scalar(select(Build).where(Build.active.is_(True)))
    if not build:
        raise KnowledgeError("知识库尚未就绪，请先生成并导入 Vulkan 资料。")
    if build.model != model_identity(config) or build.dimensions != config.embedding_dimensions:
        raise KnowledgeError("向量模型配置与当前索引不兼容，请恢复配置或重建索引。")
    profile = select_profile(build.manifest, version, extensions)
    identifiers = list(dict.fromkeys(IDENTIFIERS.findall(question)))[:12]
    if re.search(r"销毁|释放|destroy|free", question, re.I):
        for symbol in list(identifiers):
            if re.fullmatch(r"Vk[A-Z]\w+", symbol):
                command = "vkFreeMemory" if symbol == "VkDeviceMemory" else "vkDestroy" + symbol[2:]
                if command not in identifiers:
                    identifiers.insert(0, command)
        identifiers = identifiers[:12]
    # Preserve the user's intent instead of letting a pasted code block dominate
    # the semantic query; identifiers still have their own exact-search channel.
    intent = re.sub(r"```[\s\S]*?```", "", question).strip()
    semantic_query = (intent + "\n" + " ".join(identifiers)).strip() or question
    vectors, usage = await Provider(config).embed([semantic_query])
    filters = [Chunk.build_id == build.id, Chunk.profile.in_([profile["id"], "guide"])]
    semantic = list(
        await db.scalars(
            select(Chunk)
            .where(*filters)
            .order_by(Chunk.embedding.cosine_distance(vectors[0]))
            .limit(30)
        )
    )
    query = func.websearch_to_tsquery("english", question)
    document = func.to_tsvector("english", Chunk.title + " " + Chunk.text)
    lexical = list(
        await db.scalars(
            select(Chunk)
            .where(*filters, document.op("@@")(query))
            .order_by(func.ts_rank_cd(document, query).desc())
            .limit(30)
        )
    )
    exact = []
    exact_lists = []
    for identifier in identifiers:
        exact_lists.append(
            list(
                await db.scalars(
                    select(Chunk)
                    .where(
                        *filters,
                        Chunk.metadata_["identifiers"].contains([identifier]),
                    )
                    .order_by(
                        case((Chunk.text.contains("VUID-" + identifier + "-"), 0), else_=1),
                        Chunk.ordinal,
                    )
                    .limit(8)
                )
            )
        )
    # Each identifier gets candidates, even if an earlier API has many mentions.
    for rank in range(8):
        for candidates in exact_lists:
            if rank < len(candidates) and candidates[rank].id not in {c.id for c in exact}:
                exact.append(candidates[rank])
    ranks: dict[str, float] = {}
    chunks = {}
    for weight, candidates in [(1.0, semantic), (1.0, lexical), (2.0, exact)]:
        for rank, chunk in enumerate(candidates):
            ranks[chunk.id] = ranks.get(chunk.id, 0) + weight / (60 + rank + 1)
            chunks[chunk.id] = chunk
    fused = sorted(chunks.values(), key=lambda c: ranks[c.id], reverse=True)
    chosen = []
    # Reserve semantic intent alongside exact API hits; code-heavy questions
    # need the applicable rules as well as command definitions.
    for rank in range(len(fused)):
        for candidate in [
            *(semantic[rank : rank + 1] if rank < 3 else []),
            *(exact[rank : rank + 1] if rank < 3 else []),
            fused[rank],
        ]:
            if candidate.id not in {c.id for c in chosen}:
                chosen.append(candidate)
        if len(chosen) >= config.retrieval_limit:
            break
    chosen = chosen[: config.retrieval_limit]
    # Include adjacent blocks only within the same source section and variant.
    expanded = []
    seen = set()
    for chunk in chosen:
        neighbors = list(
            await db.scalars(
                select(Chunk)
                .where(
                    *filters,
                    Chunk.profile == chunk.profile,
                    Chunk.source == chunk.source,
                    Chunk.title == chunk.title,
                    Chunk.ordinal.between(chunk.ordinal - 1, chunk.ordinal + 1),
                )
                .order_by(Chunk.ordinal)
            )
        )
        for candidate in [chunk, *neighbors]:
            if candidate.id not in seen:
                expanded.append(candidate)
                seen.add(candidate.id)
        references = chunk.metadata_.get("references", [])[:4]
        if references:
            linked = list(
                await db.scalars(
                    select(Chunk)
                    .where(
                        *filters,
                        Chunk.source == chunk.source,
                        Chunk.profile == chunk.profile,
                        Chunk.metadata_["anchor"].astext.in_(references),
                    )
                    .order_by(Chunk.ordinal)
                    .limit(2)
                )
            )
            for candidate in linked:
                if candidate.id not in seen:
                    expanded.append(candidate)
                    seen.add(candidate.id)
    evidence = []
    chars = 0
    for chunk in expanded:
        if chars + len(chunk.text) > config.context_char_limit:
            continue
        evidence.append(
            {
                "number": len(evidence) + 1,
                "id": chunk.id,
                "source": chunk.source,
                "title": chunk.title,
                "text": chunk.text,
                **chunk.metadata_,
            }
        )
        chars += len(chunk.text)
    if not evidence:
        raise KnowledgeError("没有取得可用于回答的证据，请缩小问题范围或检查导入结果。")
    return evidence, {
        "build_id": build.id,
        "profile": profile,
        "target_unspecified": not version,
        "embedding_usage": usage,
    }
