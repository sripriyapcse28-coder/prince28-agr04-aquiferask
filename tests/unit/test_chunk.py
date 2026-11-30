import hashlib

import pytest

from aquiferask.ingest.chunk import (
    Block,
    Piece,
    chunk_fixed,
    chunk_structure,
    merge_tiny,
    split_blocks,
    split_long,
    split_rows,
    to_blocks,
    tokens,
)


def test_tokens_estimates_four_characters_per_token():
    assert tokens("abcdefgh") == 2


def test_tokens_returns_at_least_one():
    assert tokens("") == 1


def test_piece_calculates_sha256():
    piece = Piece(0, "text", "hello", 1, 1)
    assert piece.sha256 == hashlib.sha256(b"hello").hexdigest()


def test_fixed_returns_no_chunks_for_empty_pages():
    assert chunk_fixed([]) == []


def test_fixed_splits_long_text():
    pages = [(1, "water " * 200, [])]
    pieces = chunk_fixed(pages, max_tokens=20, overlap=5)
    assert len(pieces) > 1
    assert all(piece.tokens <= 20 for piece in pieces)


def test_fixed_chunks_have_overlap():
    pages = [(1, "water " * 200, [])]
    pieces = chunk_fixed(pages, max_tokens=20, overlap=5)
    assert len(pieces) > 1
    assert any(
        word in pieces[index + 1].text
        for index, piece in enumerate(pieces[:-1])
        for word in piece.text.split()[-5:]
    )


def test_fixed_preserves_page_numbers():
    pages = [
        (1, "first page " * 30, []),
        (2, "second page " * 30, []),
    ]
    pieces = chunk_fixed(pages, max_tokens=15, overlap=2)
    assert pieces
    assert all(piece.page_no in (1, 2) for piece in pieces)
    assert all(piece.page_end in (1, 2) for piece in pieces)


def test_fixed_rejects_overlap_equal_to_chunk_size():
    with pytest.raises(ValueError, match="overlap"):
        chunk_fixed([(1, "some text", [])], max_tokens=10, overlap=10)


def test_split_blocks_identifies_headings_lists_tables_and_code():
    text = (
        "# Recharge\n\n"
        "Intro paragraph.\n\n"
        "- First item\n"
        "- Second item\n\n"
        "| A | B |\n"
        "|---|---|\n"
        "| 1 | 2 |\n\n"
        "```python\n"
        "# This is a code comment\n"
        "print('hello')\n"
        "```\n"
    )
    blocks, still_in_code = split_blocks(text)

    kinds = [kind for kind, _ in blocks]
    assert "heading" in kinds
    assert "text" in kinds
    assert "list" in kinds
    assert "table" in kinds
    assert "code" in kinds
    assert still_in_code is False


def test_code_comment_is_not_a_heading():
    blocks, _ = split_blocks("```python\n# not a heading\nprint('hello')\n```")
    assert len(blocks) == 1
    assert blocks[0][0] == "code"


def test_code_fence_can_continue_across_pages():
    first, still_in_code = split_blocks("```python\n# comment", False)
    second, still_in_code = split_blocks(
        "print('hello')\n```\n# Real heading",
        still_in_code,
    )

    assert still_in_code is False
    assert first[0][0] == "code"
    assert second[0][0] == "code"
    assert second[1][0] == "heading"


def test_to_blocks_tracks_section_headings():
    pages = [
        (
            1,
            "# Groundwater\n\nGroundwater introduction.\n\n## Recharge\n\nRecharge information.",
            [],
        )
    ]
    blocks = to_blocks(pages)

    assert blocks[0].headings == ["Groundwater"]
    assert blocks[-1].headings == ["Groundwater", "Recharge"]


def test_split_long_splits_oversized_paragraphs():
    text = "First sentence is here. Second sentence is here. Third sentence is here."
    parts = split_long(text, max_tokens=5)

    assert len(parts) > 1
    assert all(part.strip() for part in parts)
    assert all(len(part) <= 20 for part in parts)


def test_split_rows_splits_between_list_items():
    block = Block(
        "list",
        "- first item\n- second item\n- third item\n- fourth item",
        1,
        [],
    )
    parts = split_rows(block, max_tokens=5)

    assert len(parts) > 1
    assert all(part.startswith("- ") for part in parts)


def test_split_rows_repeats_table_header():
    block = Block(
        "table",
        "| Name |\n|---|\n| first |\n| second |\n| third |",
        1,
        [],
    )
    parts = split_rows(block, max_tokens=3)

    assert len(parts) > 1
    assert all(part.startswith("| Name |\n|---|") for part in parts)


def test_merge_tiny_combines_small_neighbouring_units():
    units = [
        ("text", "a" * 40, 1, 1),
        ("text", "b" * 80, 1, 1),
    ]

    merged = merge_tiny(units, max_tokens=40)

    assert len(merged) == 1
    assert "a" * 40 in merged[0][1]
    assert "b" * 80 in merged[0][1]


def test_structure_creates_parent_and_child_chunks():
    paragraph = "Groundwater recharge information. " * 30
    pages = [
        (
            1,
            "# Groundwater\n\n" + "\n\n".join([paragraph] * 5),
            [],
        )
    ]

    pieces = chunk_structure(pages, max_tokens=40)

    parents = [piece for piece in pieces if piece.kind == "parent"]
    children = [piece for piece in pieces if piece.parent is not None]

    assert parents
    assert children
    assert all(child.parent in {parent.ordinal for parent in parents} for child in children)
    assert all(child.kind != "parent" for child in children)
