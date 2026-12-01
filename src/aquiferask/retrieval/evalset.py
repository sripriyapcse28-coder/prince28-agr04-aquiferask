"""Helpers for loading and scoring the retrieval evaluation set."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class Case:
    q: str
    expect: list[dict[str, Any]]

    @property
    def answerable(self) -> bool:
        return bool(self.expect)


def load_cases(path: Path) -> list[Case]:
    """Load JSONL evaluation cases, skipping blank lines and TODO placeholders."""
    cases = []

    for line_number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip() or "TODO" in line:
            continue

        try:
            data = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON on line {line_number}: {exc}") from exc

        cases.append(Case(q=data["q"], expect=data["expect"]))

    return cases


def matches(expect: dict[str, Any], row: dict[str, Any]) -> bool:
    """Return whether a retrieved row matches an expected document and optional page."""
    searchable = " ".join(
        str(row.get(field) or "") for field in ("document", "url", "path")
    ).casefold()

    if str(expect["doc"]).casefold() not in searchable:
        return False

    expected_page = expect.get("page")
    if expected_page is None:
        return True

    page_start = row.get("page_no")
    page_end = row.get("page_end", page_start)

    if page_start is None:
        return False

    return int(page_start) <= int(expected_page) <= int(page_end)


def first_hit(case: Case, rows: list[dict[str, Any]]) -> int | None:
    """Return the one-based rank of the first relevant row, or None."""
    for rank, row in enumerate(rows, 1):
        if any(matches(expected, row) for expected in case.expect):
            return rank

    return None


def summarise(ranks: list[int | None], k: int = 5) -> dict[str, float]:
    """Calculate hit@k and mean reciprocal rank."""
    if not ranks:
        return {f"hit@{k}": 0.0, "mrr": 0.0}

    hits = sum(rank is not None and rank <= k for rank in ranks)
    reciprocal_ranks = [1 / rank if rank is not None else 0.0 for rank in ranks]

    return {
        f"hit@{k}": round(hits / len(ranks), 3),
        "mrr": round(sum(reciprocal_ranks) / len(ranks), 3),
    }
