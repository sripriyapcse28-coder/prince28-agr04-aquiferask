"""Cut document pages into chunks that can be embedded, searched and cited.

Two strategies:
- fixed: token-sized windows with overlap
- structure: follows headings, paragraphs, lists, tables and code blocks

Token counts are estimated as characters / 4.
"""

from __future__ import annotations

import bisect
import hashlib
import re
from dataclasses import dataclass, field
from itertools import groupby

from aquiferask.ingest.parse import FENCE, HEADING, heading_title

CHARS = 4
PARENT_TOKENS = 1200
MIN_TOKENS = 40

BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")

Pages = list[tuple[int, str, list[str]]]


def tokens(text: str) -> int:
    """Estimate token count using four characters per token."""
    return max(1, len(text) // CHARS)


@dataclass
class Block:
    """One unit of a page belonging together."""

    kind: str
    text: str
    page_no: int
    headings: list[str]


@dataclass
class Piece:
    """A chunk before it is stored.

    parent is the ordinal of its parent piece, if one exists.
    """

    ordinal: int
    kind: str
    text: str
    page_no: int
    page_end: int
    headings: list[str] = field(default_factory=list)
    parent: int | None = None

    @property
    def tokens(self) -> int:
        return tokens(self.text)

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------
# Strategy 1: fixed windows
# ---------------------------------------------------------------------


def heading_marks(
    pages: Pages,
) -> tuple[str, list[int], list[int], list[list[str]]]:
    """Join pages and remember where pages and sections start."""
    parts: list[str] = []
    page_starts: list[int] = []
    marks = [0]
    paths = [list(pages[0][2]) if pages else []]

    offset = 0
    in_code = False

    for _, text, start_path in pages:
        page_starts.append(offset)
        path = list(start_path)

        for line in text.splitlines(keepends=True):
            if FENCE.match(line):
                in_code = not in_code
            elif not in_code and (match := HEADING.match(line.rstrip("\n"))):
                path = path[: len(match[1]) - 1] + [heading_title(match[2])]
                marks.append(offset)
                paths.append(list(path))

            offset += len(line)

        parts.append(text)
        offset += 2

    return "\n\n".join(parts), page_starts, marks, paths


def chunk_fixed(
    pages: Pages,
    max_tokens: int = 400,
    overlap: int = 60,
) -> list[Piece]:
    """Create fixed-size windows with overlapping text."""
    if max_tokens <= 0:
        raise ValueError("max_tokens must be positive")
    if overlap < 0 or overlap >= max_tokens:
        raise ValueError("overlap must be non-negative and smaller than chunk size")

    text, page_starts, marks, paths = heading_marks(pages)
    if not text.strip():
        return []

    numbers = [page_no for page_no, _, _ in pages]
    size = max_tokens * CHARS
    step = (max_tokens - overlap) * CHARS

    pieces: list[Piece] = []
    start = 0

    while start < len(text):
        end = min(len(text), start + size)

        if end < len(text):
            space = text.rfind(" ", start + size * 3 // 4, end)
            if space > start:
                end = space

        body = text[start:end].strip()

        if body:
            first_index = max(0, bisect.bisect_right(page_starts, start) - 1)
            last_index = max(
                0,
                bisect.bisect_right(page_starts, max(start, end - 1)) - 1,
            )
            path_index = max(0, bisect.bisect_right(marks, start) - 1)

            pieces.append(
                Piece(
                    ordinal=len(pieces),
                    kind="text",
                    text=body,
                    page_no=numbers[first_index],
                    page_end=numbers[last_index],
                    headings=list(paths[path_index]),
                )
            )

        if end >= len(text):
            break

        start = max(start + 1, end - (size - step))
        space = text.find(" ", start, min(start + 40, len(text)))

        if space > start:
            start = space + 1

    return pieces


# ---------------------------------------------------------------------
# Strategy 2: structure-aware chunks
# ---------------------------------------------------------------------


def split_blocks(
    text: str,
    in_code: bool = False,
) -> tuple[list[tuple[str, str]], bool]:
    """Split one page into heading, code, table, list and text blocks."""
    out: list[tuple[str, str]] = []
    kind = "code" if in_code else ""
    lines: list[str] = []

    def flush() -> None:
        nonlocal kind, lines

        body = "\n".join(lines).strip("\n")
        if body.strip():
            out.append((kind, body))

        kind = ""
        lines = []

    for line in text.splitlines():
        if kind == "code":
            lines.append(line)
            if FENCE.match(line) and len(lines) > 1:
                flush()

        elif FENCE.match(line):
            flush()
            kind = "code"
            lines = [line]

        elif HEADING.match(line):
            flush()
            out.append(("heading", line.strip()))

        elif not line.strip():
            flush()

        else:
            is_table = line.lstrip().startswith("|")
            new = "table" if is_table else "list" if BULLET.match(line) else "text"

            if kind == "list" and new == "text":
                new = "list"

            if kind and new != kind:
                flush()

            kind = new
            lines.append(line)

    still_in_code = kind == "code"
    flush()

    return out, still_in_code


def to_blocks(pages: Pages) -> list[Block]:
    """Convert pages into blocks carrying page numbers and heading paths."""
    blocks: list[Block] = []
    in_code = False

    for page_no, text, start_path in pages:
        path = list(start_path)
        waiting: list[str] = []

        pieces, in_code = split_blocks(text, in_code)

        for kind, piece in pieces:
            if kind == "heading":
                match = HEADING.match(piece)
                if match:
                    path = path[: len(match[1]) - 1] + [heading_title(match[2])]
                    waiting.append(piece)
                continue

            body = "\n\n".join([*waiting, piece])
            blocks.append(Block(kind, body, page_no, list(path)))
            waiting = []

    return blocks


def split_long(text: str, max_tokens: int) -> list[str]:
    """Split long paragraphs at sentence boundaries, then at words."""
    limit = max_tokens * CHARS
    parts: list[str] = []
    current = ""

    for sentence in SENTENCE_END.split(text):
        while len(sentence) > limit:
            cut = sentence.rfind(" ", limit // 2, limit)
            cut = cut if cut > 0 else limit

            if current:
                parts.append(current)
                current = ""

            parts.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()

        if current and len(current) + 1 + len(sentence) > limit:
            parts.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()

    if current:
        parts.append(current)

    return parts


def split_rows(block: Block, max_tokens: int) -> list[str]:
    """Split long lists, tables or code blocks between lines."""
    lines = block.text.split("\n")

    is_table = block.kind == "table" and len(lines) > 2
    head = lines[:2] if is_table else []
    rows = lines[2:] if head else lines

    parts: list[str] = []
    current = list(head)

    for row in rows:
        if len(current) > len(head) and tokens("\n".join([*current, row])) > max_tokens:
            parts.append("\n".join(current))
            current = list(head)

        current.append(row)

    if len(current) > len(head):
        parts.append("\n".join(current))

    return parts


def merge_tiny(
    units: list[tuple[str, str, int, int]],
    max_tokens: int,
) -> list[tuple[str, str, int, int]]:
    """Merge tiny chunks with a neighbouring chunk when possible."""
    merged: list[tuple[str, str, int, int]] = []

    for unit in units:
        small = bool(merged and min(tokens(unit[1]), tokens(merged[-1][1])) < MIN_TOKENS)

        if small and tokens(merged[-1][1]) + tokens(unit[1]) <= max_tokens * 5 // 4:
            last = merged.pop()
            kind = last[0] if last[0] == unit[0] else "text"
            unit = (
                kind,
                f"{last[1]}\n\n{unit[1]}",
                last[2],
                unit[3],
            )

        merged.append(unit)

    return merged


def section_units(
    blocks: list[Block],
    max_tokens: int,
) -> list[tuple[str, str, int, int]]:
    """Pack blocks into units belonging to the same section."""
    units: list[tuple[str, str, int, int]] = []
    run: list[Block] = []

    def flush() -> None:
        if run:
            kinds = {block.kind for block in run}
            kind = kinds.pop() if len(kinds) == 1 else "text"

            units.append(
                (
                    kind,
                    "\n\n".join(block.text for block in run),
                    run[0].page_no,
                    run[-1].page_no,
                )
            )
            run.clear()

    for block in blocks:
        size = tokens(block.text)

        if size > max_tokens:
            flush()

            if block.kind == "text":
                parts = split_long(block.text, max_tokens)
            elif block.kind == "list" or size > max_tokens * 3:
                parts = split_rows(block, max_tokens)
            else:
                parts = [block.text]

            units.extend((block.kind, part, block.page_no, block.page_no) for part in parts)
            continue

        if run and sum(tokens(item.text) for item in run) + size > max_tokens:
            flush()

        run.append(block)

    flush()

    return merge_tiny(units, max_tokens)


def chunk_structure(
    pages: Pages,
    max_tokens: int = 400,
    overlap: int = 0,
) -> list[Piece]:
    """Create section-aware chunks and parent chunks.

    Overlap is intentionally unused: boundaries follow document structure.
    """
    if max_tokens <= 0:
        raise ValueError("max_tokens must be positive")

    pieces: list[Piece] = []

    for path, group in groupby(
        to_blocks(pages),
        key=lambda block: tuple(block.headings),
    ):
        units = section_units(list(group), max_tokens)

        families: list[list[tuple[str, str, int, int]]] = []
        family: list[tuple[str, str, int, int]] = []
        size = 0

        for unit in units:
            unit_size = tokens(unit[1])

            if family and size + unit_size > PARENT_TOKENS:
                families.append(family)
                family = []
                size = 0

            family.append(unit)
            size += unit_size

        if family:
            families.append(family)

        for family in families:
            parent: int | None = None

            if len(family) > 1:
                parent = len(pieces)
                parent_text = "\n\n".join(unit[1] for unit in family)

                pieces.append(
                    Piece(
                        ordinal=parent,
                        kind="parent",
                        text=parent_text,
                        page_no=family[0][2],
                        page_end=family[-1][3],
                        headings=list(path),
                    )
                )

            for kind, text, first, last in family:
                pieces.append(
                    Piece(
                        ordinal=len(pieces),
                        kind=kind,
                        text=text,
                        page_no=first,
                        page_end=last,
                        headings=list(path),
                        parent=parent,
                    )
                )

    return pieces


# ---------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------

STRATEGIES = {
    "fixed": chunk_fixed,
    "structure": chunk_structure,
}


def chunk_pages(
    pages: Pages,
    strategy: str = "structure",
    max_tokens: int = 400,
    overlap: int = 60,
) -> list[Piece]:
    """Chunk pages using the selected strategy."""
    if strategy not in STRATEGIES:
        raise ValueError(f"unknown strategy {strategy!r}: use one of {sorted(STRATEGIES)}")

    if max_tokens <= 0:
        raise ValueError("max_tokens must be positive")

    if overlap < 0:
        raise ValueError("overlap must be non-negative")

    return STRATEGIES[strategy](pages, max_tokens, overlap)
