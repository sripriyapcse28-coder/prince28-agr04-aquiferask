"""Measure chunks, inspect samples, and write statistics into NOTES.md.

Examples:
    uv run python scripts/chunk_stats.py
    uv run python scripts/chunk_stats.py --spot 5
    uv run python scripts/chunk_stats.py --spot 5 --strategy fixed --seed 3
"""

import argparse
import asyncio
import sys
from pathlib import Path

from aquiferask.config import get_settings
from aquiferask.db.chunks import BUCKETS, ChunkRepository
from aquiferask.db.session import make_engine, make_sessionmaker
from aquiferask.ingest.chunk import STRATEGIES

START = "<!-- chunks:start -->"
END = "<!-- chunks:end -->"

BUCKET_EDGES = (*BUCKETS, 10**9)

BUCKET_LABELS = [
    f"{low}-{high - 1}"
    for low, high in zip(
        BUCKET_EDGES,
        BUCKET_EDGES[1:],
        strict=False,
    )
]


def table(stats: list[dict], limit: int) -> str:
    """Build a Markdown comparison report."""
    lines = [
        "## Chunking statistics",
        "",
        f"Configured target size: **{limit} tokens**",
        "",
        (
            "| Strategy | Documents | Chunks | Parents | Tokens | Min | P10 | Median | "
            "P90 | Max | Tiny | Over target | Duplicates |"
        ),
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]

    for item in stats:
        lines.append(
            "| "
            + " | ".join(
                str(value)
                for value in (
                    item["strategy"],
                    item["documents"],
                    item["chunks"],
                    item["parents"],
                    item["tokens"],
                    item["min"],
                    item["p10"],
                    item["median"],
                    item["p90"],
                    item["max"],
                    item["tiny"],
                    item["over"],
                    item["duplicates"],
                )
            )
            + " |"
        )

    lines.extend(
        [
            "",
            "### Chunk types",
            "",
            "| Strategy | Text | List | Table | Code | Other | Biggest document |",
            "|---|---:|---:|---:|---:|---:|---|",
        ]
    )

    for item in stats:
        kinds = item["kinds"]
        known = sum(kinds.get(key, 0) for key in ("text", "list", "table", "code"))
        other = sum(kinds.values()) - known
        biggest = item["biggest"].replace("|", "/") or "—"

        lines.append(
            f"| {item['strategy']} "
            f"| {kinds.get('text', 0)} "
            f"| {kinds.get('list', 0)} "
            f"| {kinds.get('table', 0)} "
            f"| {kinds.get('code', 0)} "
            f"| {other} "
            f"| {biggest} |"
        )

    lines.extend(
        [
            "",
            "### Chunk-size distribution",
            "",
            "| Strategy | " + " | ".join(BUCKET_LABELS) + " |",
            "|---|" + "---:|" * len(BUCKET_LABELS),
        ]
    )

    for item in stats:
        lines.append(
            f"| {item['strategy']} | "
            + " | ".join(str(value) for value in item["histogram"])
            + " |"
        )

    lines.extend(
        [
            "",
            "_Parent chunks are counted separately and excluded from the chunk-size statistics._",
        ]
    )

    return "\n".join(lines)


def write_notes(path: Path, block: str) -> None:
    """Replace the generated report while preserving the rest of NOTES.md."""
    original = path.read_text(encoding="utf-8") if path.exists() else ""

    has_start = START in original
    has_end = END in original

    if has_start != has_end:
        raise ValueError(f"{path} must contain both {START} and {END}, or neither.")

    if has_start:
        before, remainder = original.split(START, maxsplit=1)
        _, after = remainder.split(END, maxsplit=1)
        updated = f"{before}{START}\n{block}\n{END}{after}"
    else:
        separator = "\n" if original and not original.endswith("\n") else ""
        updated = f"{original}{separator}\n{START}\n{block}\n{END}\n"

    path.write_text(updated, encoding="utf-8")


async def main_async(args: argparse.Namespace) -> int:
    settings = get_settings()
    limit = settings.chunk_tokens
    engine = make_engine(settings)

    try:
        async with make_sessionmaker(engine)() as session:
            repo = ChunkRepository(session)

            if args.spot:
                strategy = args.strategy or settings.chunk_strategy
                samples = await repo.sample(strategy, args.spot, args.seed)

                if not samples:
                    print(
                        f"No chunks found for strategy '{strategy}'.",
                        file=sys.stderr,
                    )
                    return 1

                for row in samples:
                    heading_path = " > ".join(row["headings"]) or "(no heading)"

                    print(
                        f"\n--- Chunk {row['id']} ---\n"
                        f"Document: {row['document']}\n"
                        f"Page: {row['page']}\n"
                        f"Headings: {heading_path}\n"
                        f"Kind: {row['kind']}\n"
                        f"Tokens: {row['tokens']}\n\n"
                        f"{row['text']}\n"
                    )

                return 0

            stats = [await repo.stats(name, limit) for name in sorted(STRATEGIES)]

    finally:
        await engine.dispose()

    stats = [item for item in stats if item["chunks"]]

    if not stats:
        print(
            "No chunks yet. Run: uv run python scripts/chunk_corpus.py",
            file=sys.stderr,
        )
        return 1

    report = table(stats, limit)
    print(report)

    notes_path = Path(args.notes)
    write_notes(notes_path, report)

    print(f"\nWritten to {notes_path} between the chunks markers.")

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n")[0],
    )
    parser.add_argument(
        "--spot",
        type=int,
        default=0,
        help="print this many random chunks instead of the statistics",
    )
    parser.add_argument(
        "--strategy",
        choices=sorted(STRATEGIES),
        help="strategy to sample (default: CHUNK_STRATEGY)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=11,
        help="random seed for reproducible samples",
    )
    parser.add_argument(
        "--notes",
        default="NOTES.md",
        help="file where the statistics report is written",
    )

    args = parser.parse_args()

    if args.spot < 0:
        parser.error("--spot cannot be negative")

    return asyncio.run(main_async(args))


if __name__ == "__main__":
    sys.exit(main())
