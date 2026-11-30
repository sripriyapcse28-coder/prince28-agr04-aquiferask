"""Cut every parsed document into chunks and store them in the chunks table.

Examples:
    uv run python scripts/chunk_corpus.py
    uv run python scripts/chunk_corpus.py --strategy fixed
    uv run python scripts/chunk_corpus.py --rebuild --tokens 300
"""

import argparse
import asyncio
import sys
import time

from aquiferask.config import get_settings
from aquiferask.db.chunks import ChunkRepository
from aquiferask.db.session import make_engine, make_sessionmaker
from aquiferask.ingest.chunk import STRATEGIES, chunk_pages


async def main_async(args: argparse.Namespace) -> int:
    settings = get_settings()

    strategy = args.strategy or settings.chunk_strategy
    size = args.tokens if args.tokens is not None else settings.chunk_tokens
    overlap = settings.chunk_overlap if args.overlap is None else args.overlap

    if size < 1:
        print("--tokens must be greater than zero.", file=sys.stderr)
        return 2

    if overlap < 0:
        print("--overlap cannot be negative.", file=sys.stderr)
        return 2

    engine = make_engine(settings)
    started = time.perf_counter()
    documents = 0
    chunks = 0

    try:
        async with make_sessionmaker(engine)() as session:
            repo = ChunkRepository(session)

            todo = await repo.todo(strategy, rebuild=args.rebuild)

            for document in todo:
                pages = await repo.pages(document.id)
                pieces = chunk_pages(pages, strategy, size, overlap)

                chunks += await repo.replace(
                    document,
                    strategy,
                    pieces,
                )
                documents += 1

                print(
                    f"Processed document {document.id}: "
                    f"{document.title[:60]} -> "
                    f"{sum(piece.kind != 'parent' for piece in pieces)} chunks"
                )

    finally:
        await engine.dispose()

    seconds = time.perf_counter() - started

    print(f"\n{strategy}: {documents} document(s) -> {chunks} chunk(s) in {seconds:.1f} s")

    if not documents:
        print(
            "Nothing to do: every document already has chunks "
            "for this strategy. Use --rebuild to cut them again."
        )

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n")[0],
    )
    parser.add_argument(
        "--strategy",
        choices=sorted(STRATEGIES),
        help="chunking strategy (default: CHUNK_STRATEGY)",
    )
    parser.add_argument(
        "--tokens",
        type=int,
        help="chunk size in tokens (default: CHUNK_TOKENS)",
    )
    parser.add_argument(
        "--overlap",
        type=int,
        help="overlap in tokens (used by fixed strategy)",
    )
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="cut every document again, replacing existing chunks",
    )

    return asyncio.run(main_async(parser.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
