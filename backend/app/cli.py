import asyncio
import math
from pathlib import Path

import typer
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import session_factory
from app.documents import digest, load_prepared
from app.models import Build, Chunk, EmbeddingCache
from app.providers import Provider, model_identity

cli = typer.Typer(help="Vulkan RAG import tools. A dry run never calls a model API.")


@cli.callback()
def main():
    """Manage local evidence indexes."""


@cli.command()
def ingest(
    prepared: Path,
    refs: Path = Path("../ref"),
    execute: bool = typer.Option(False, help="Explicitly start embedding requests"),
    batch_size: int = typer.Option(12, min=1, max=64),
    max_batches: int = typer.Option(0, min=0, help="0 means no batch limit"),
):
    """Inspect a prepared corpus; pass --execute to import it."""
    try:
        manifest, chunks = load_prepared(prepared, refs)
        config = settings()
        characters = sum(len(c["text"]) for c in chunks)
        # This is deliberately labelled an approximation, not provider billing truth.
        tokens = math.ceil(characters / 3)
        typer.echo(
            f"Evidence units: {len(chunks)}; characters: {characters}; approximate tokens: {tokens}"
        )
        if config.embedding_price_per_million_tokens is not None:
            typer.echo(
                f"Approximate full-corpus embedding cost (configured currency): {tokens / 1_000_000 * config.embedding_price_per_million_tokens:.4f}; actual billing may differ."
            )
        else:
            typer.echo("Cost unavailable: provider price is not configured.")
        if not execute:
            typer.echo("Dry run only. Use --execute to start; --max-batches bounds new requests.")
            return
        asyncio.run(import_chunks(manifest, chunks, batch_size, max_batches))
    except Exception as exc:
        # Provider errors are sanitised; do not print tracebacks or connection URLs.
        from app.providers import ProviderError

        if isinstance(exc, (ValueError, FileNotFoundError, ProviderError)):
            typer.echo(str(exc), err=True)
        else:
            typer.echo(
                "Import failed; the previous active index is preserved. Check database connectivity and input files.",
                err=True,
            )
        raise typer.Exit(1) from None


async def import_chunks(manifest, chunks, batch_size, max_batches):
    config = settings()
    provider = Provider(config)
    provider.require("embedding")
    identity = model_identity(config)
    build_id = digest({"manifest": manifest, "model": identity})
    factory = session_factory()
    # Keep a dedicated connection for a session-level advisory lock across checkpoints.
    async with factory.kw["bind"].connect() as lock:
        acquired = await lock.scalar(text("SELECT pg_try_advisory_lock(741693102)"))
        await lock.commit()
        if not acquired:
            raise ValueError("Another importer is running. Retry after it finishes.")
        try:
            async with factory() as db:
                build = await db.get(Build, build_id)
                if build and build.status == "ready":
                    await activate(db, build)
                    typer.echo("This build is already complete; activated without API calls.")
                    return
                if not build:
                    build = Build(
                        id=build_id,
                        manifest=manifest,
                        model=identity,
                        dimensions=config.embedding_dimensions,
                        chunk_count=len(chunks),
                    )
                    db.add(build)
                    await db.commit()
                existing = set(await db.scalars(select(Chunk.id).where(Chunk.build_id == build_id)))
                pending = [
                    (i, c, digest({"build": build_id, "ordinal": i, "chunk": c}))
                    for i, c in enumerate(chunks)
                ]
                pending = [(i, c, id) for i, c, id in pending if id not in existing]
                requests = 0
                for offset in range(0, len(pending), batch_size):
                    batch = pending[offset : offset + batch_size]
                    cached = {}
                    missing = {}
                    for _, chunk, _ in batch:
                        key = digest({"text": chunk["text"], "model": identity})
                        found = await db.get(EmbeddingCache, key)
                        if found:
                            cached[key] = list(found.embedding)
                        else:
                            missing[key] = chunk["text"]
                    if missing:
                        if max_batches and requests >= max_batches:
                            typer.echo(
                                "Batch limit reached; build remains incomplete. Run the same command to resume."
                            )
                            return
                        vectors, _ = await provider.embed(list(missing.values()))
                        requests += 1
                        for key, vector in zip(missing, vectors, strict=True):
                            db.add(EmbeddingCache(key=key, embedding=vector))
                            cached[key] = vector
                    for ordinal, chunk, id in batch:
                        key = digest({"text": chunk["text"], "model": identity})
                        db.add(
                            Chunk(
                                id=id,
                                build_id=build_id,
                                ordinal=ordinal,
                                profile=chunk["profile"],
                                source=chunk["source"],
                                title=chunk["title"],
                                text=chunk["text"],
                                metadata_=chunk["metadata"],
                                embedding=cached[key],
                            )
                        )
                    await db.commit()
                    typer.echo(
                        f"Saved {len(existing) + min(offset + batch_size, len(pending))}/{len(chunks)}"
                    )
                await activate(db, build)
                typer.echo(f"Active build: {build_id}")
        finally:
            await lock.execute(text("SELECT pg_advisory_unlock(741693102)"))
            await lock.commit()


async def activate(db: AsyncSession, build: Build):
    await db.execute(update(Build).where(Build.active.is_(True)).values(active=False))
    await db.flush()
    build.status = "ready"
    build.active = True
    await db.commit()


if __name__ == "__main__":
    cli()
