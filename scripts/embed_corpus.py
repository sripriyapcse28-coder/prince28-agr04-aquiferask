"""Embed document chunks and cache their vectors."""

import argparse
import asyncio
import sys
import time

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from aquiferask.config import get_settings
from aquiferask.ingest.embed import (
    ApiEmbedder,
    EmbeddingError,
    TokenPace,
    build_embedder,
    cache_counts,
    embed_chunks,
)


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    model = args.model or settings.embed_model
    dims = args.dims or settings.embed_dims
    strategy = args.strategy or settings.chunk_strategy

    embedder = build_embedder(settings, model, dims)

    if embedder is None:
        print("No embedding API key found.")
        print("Set EMBED_API_KEY or GEMINI_API_KEY in .env.")
        return 1

    engine = create_async_engine(
        settings.database_url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
    )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    started = time.perf_counter()

    try:
        async with session_factory() as session:
            before = await cache_counts(session, embedder, strategy)

            print(
                f"{embedder.model} ({embedder.dims} numbers), "
                f"strategy {strategy}: {before['texts']} chunk texts, "
                f"{before['cached']} in the cache, "
                f"{before['missing']} to embed"
            )

            def show_progress(done: int, total: int) -> None:
                print(f"  embedded {done}/{total}")

            try:
                counts = await embed_chunks(
                    session,
                    embedder,
                    strategy,
                    batch=settings.embed_batch,
                    pace=TokenPace(args.tpm or settings.embed_tpm),
                    limit=args.limit,
                    progress=show_progress,
                )
            except EmbeddingError as exc:
                print(f"Embedding stopped: {exc}")
                print("Completed batches were saved. Run the script again to resume.")
                return 1

            elapsed = time.perf_counter() - started
            requests = getattr(embedder, "requests", 0)

            print(
                f"Done: embedded={counts['embedded']}, "
                f"tokens={counts['tokens']}, "
                f"requests={requests}, "
                f"elapsed={elapsed:.1f}s, "
                f"estimated_text={counts['tokens'] * 4 / 1_000_000:.2f} MB"
            )

            return 0

    finally:
        await engine.dispose()
        if isinstance(embedder, ApiEmbedder):
            await embedder.aclose()


def main() -> int:
    parser = argparse.ArgumentParser(description="Embed and cache document chunks.")
    parser.add_argument("--model")
    parser.add_argument("--dims", type=int)
    parser.add_argument("--strategy", choices=["fixed", "structure"])
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--tpm", type=int)
    args = parser.parse_args()

    return asyncio.run(run(args))


if __name__ == "__main__":
    sys.exit(main())
