"""Compare embedding models on your own questions.

Example:
    uv run python scripts/compare_embeddings.py
    local:BAAI/bge-base-en-v1.5 local:BAAI/bge-small-en-v1.5 --show
"""

import argparse
import asyncio
import statistics
import sys
import time
from pathlib import Path

from sqlalchemy import select

from aquiferask.config import get_settings
from aquiferask.db.models import Chunk, Document, EmbeddingCache
from aquiferask.db.session import make_engine, make_sessionmaker
from aquiferask.ingest.embed import (
    EmbeddingError,
    TokenPace,
    build_embedder,
    cosine,
    embed_chunks,
)
from aquiferask.retrieval.evalset import first_hit, load_cases, summarise

START, END = "<!-- embeddings:start -->", "<!-- embeddings:end -->"


async def load_vectors(session, embedder, strategy):
    stmt = (
        select(Chunk, Document.title, Document.source_url, EmbeddingCache.vector)
        .join(Document, Document.id == Chunk.document_id)
        .join(EmbeddingCache, EmbeddingCache.sha256 == Chunk.sha256)
        .where(
            Chunk.strategy == strategy,
            Chunk.kind != "parent",
            EmbeddingCache.model == embedder.model,
            EmbeddingCache.dims == embedder.dims,
        )
    )

    rows = []
    for chunk, title, url, vector in await session.execute(stmt):
        row = {
            "document": title,
            "url": url,
            "path": chunk.metadata_.get("path", ""),
            "page_no": chunk.page_no,
            "page_end": chunk.page_end,
            "text": chunk.text,
        }
        rows.append((row, vector))

    return rows


def top(question, rows, k):
    scored = sorted(
        ((cosine(question, vector), row) for row, vector in rows),
        key=lambda item: -item[0],
    )
    return [{**row, "score": round(score, 3)} for score, row in scored[:k]]


async def run_model(session, settings, spec, cases, args):
    name, _, size = spec.partition("@")
    embedder = build_embedder(settings, name, int(size) if size else None)

    if embedder is None:
        raise EmbeddingError("Could not build embedder")

    try:
        strategy = settings.chunk_strategy

        made = await embed_chunks(
            session,
            embedder,
            strategy,
            batch=settings.embed_batch,
            pace=TokenPace(settings.embed_tpm),
        )

        rows = await load_vectors(session, embedder, strategy)

        started = time.perf_counter()
        questions = await embedder.embed(
            [case.q for case in cases],
            query=True,
        )
        millis = (time.perf_counter() - started) * 1000 / max(1, len(cases))

        ranks = []
        best = {"yes": [], "no": []}
        lists = []

        for case, vector in zip(cases, questions, strict=True):
            results = top(vector, rows, max(args.k, 20))
            lists.append(results[: args.k])

            best["yes" if case.answerable else "no"].append(results[0]["score"] if results else 0.0)

            if case.answerable:
                ranks.append(first_hit(case, results))

        return {
            "label": f"{embedder.model} @ {embedder.dims}",
            "new": made["embedded"],
            "chunks": len(rows),
            "mb": len(rows) * embedder.dims * 4 / 1e6,
            "ms": millis,
            "ranks": ranks,
            "lists": lists,
            "best_yes": (statistics.median(best["yes"]) if best["yes"] else 0.0),
            "best_no": max(best["no"]) if best["no"] else 0.0,
            **summarise(ranks, args.k),
        }
    finally:
        if hasattr(embedder, "aclose"):
            await embedder.aclose()


def report(results, cases, k):
    lines = [
        f"| Model @ size | Hit@{k} | MRR | Vectors | MB | ms per question | "
        "Best score: answerable (median) | unanswerable (max) |",
        "|---|---|---|---|---|---|---|---|",
    ]

    for result in results:
        lines.append(
            f"| {result['label']} | {result[f'hit@{k}']:.0%} | "
            f"{result['mrr']:.2f} | {result['chunks']:,} | "
            f"{result['mb']:.1f} | {result['ms']:.0f} | "
            f"{result['best_yes']:.2f} | {result['best_no']:.2f} |"
        )

    answerable = [case for case in cases if case.answerable]

    lines += [
        "",
        "Rank of the first right chunk for every answerable question (- = not in the top 20):",
        "",
    ]

    lines += [
        "| # | Question | " + " | ".join(result["label"] for result in results) + " |",
        "|---|---|" + "---|" * len(results),
    ]

    for index, case in enumerate(answerable):
        ranks = " | ".join(str(result["ranks"][index] or "-") for result in results)
        lines.append(f"| {index + 1} | {case.q[:70].replace('|', '/')} | {ranks} |")

    return "\n".join(lines)


def write_notes(path, block):
    text = path.read_text(encoding="utf-8") if path.exists() else "# Notes\n"
    body = f"{START}\n{block}\n{END}"

    if START in text and END in text:
        text = text[: text.index(START)] + body + text[text.index(END) + len(END) :]
    else:
        text = text.rstrip("\n") + f"\n\n## D12 · Embedding models compared\n\n{body}\n"

    path.write_text(text, encoding="utf-8")


async def main_async(args):
    settings = get_settings()
    cases = load_cases(Path(args.set))

    if not any(case.answerable for case in cases):
        print("Fill in expected answers first.")
        return 1

    engine = make_engine(settings)
    results = []

    try:
        async with make_sessionmaker(engine)() as session:
            for spec in args.models:
                try:
                    result = await run_model(session, settings, spec, cases, args)
                except EmbeddingError as error:
                    print(f"{spec}: stopped: {error}")
                    return 1

                results.append(result)
                print(f"{result['label']}: {result['new']} chunk(s) embedded now")
    finally:
        await engine.dispose()

    if args.show:
        for index, case in enumerate(cases):
            print(f"\nQ{index + 1}. {case.q}")

            for result in results:
                print(f"  {result['label']}")

                for row in result["lists"][index]:
                    start = " ".join(row["text"].split())[:70]
                    title = row["document"][:30]
                    print(f"    {row['score']:.3f} {title} p.{row['page_no']} {start}")

    block = report(results, cases, args.k)
    print("\n" + block)

    write_notes(Path(args.notes), block)
    print(f"\nWritten to {args.notes} between the embeddings markers.")

    return 0


def main():
    parser = argparse.ArgumentParser(
        description="Compare embedding models on your evaluation questions"
    )
    parser.add_argument("models", nargs="+")
    parser.add_argument("--set", default="eval/retrieval_set.jsonl")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--show", action="store_true")
    parser.add_argument("--notes", default="NOTES.md")

    return asyncio.run(main_async(parser.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
