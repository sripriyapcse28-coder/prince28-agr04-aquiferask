"""add chunk embedding and hnsw index

Revision ID: 19aa6a5d5d57
Revises: 7787f1ea72c1
Create Date: 2026-12-02 11:15:27.624989
"""

from collections.abc import Sequence

import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "19aa6a5d5d57"
down_revision: str | Sequence[str] | None = "7787f1ea72c1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""

    # Enable the PostgreSQL vector extension.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    # Add the 768-dimensional BGE embedding column.
    op.add_column(
        "chunks",
        sa.Column(
            "embedding",
            pgvector.sqlalchemy.vector.VECTOR(dim=768),
            nullable=True,
        ),
    )

    # Create an HNSW index for cosine similarity searches.
    op.create_index(
        "ix_chunks_embedding_hnsw",
        "chunks",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_with={
            "m": 16,
            "ef_construction": 64,
        },
        postgresql_ops={
            "embedding": "vector_cosine_ops",
        },
    )


def downgrade() -> None:
    """Downgrade schema."""

    # Remove the HNSW index.
    op.drop_index(
        "ix_chunks_embedding_hnsw",
        table_name="chunks",
    )

    # Remove the embedding column.
    op.drop_column("chunks", "embedding")
