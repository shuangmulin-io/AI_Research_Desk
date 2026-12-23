"""Add collection_memories table for cross-run verified fact store.

Revision ID: 0003_add_collection_memories
Revises: 0002_add_run_spans
Create Date: 2026-12-23
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0003_add_collection_memories"
down_revision: Union[str, None] = "0002_add_run_spans"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "collection_memories",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("collection_id", sa.String(length=36), nullable=False),
        sa.Column("source_run_id", sa.String(length=36), nullable=True),
        sa.Column("fact_text", sa.Text(), nullable=False),
        sa.Column("fact_hash", sa.String(length=64), nullable=False),
        sa.Column("claim_type", sa.String(length=64), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("verification_notes", sa.Text(), nullable=True),
        sa.Column("source_document_ids_json", sa.Text(), nullable=True),
        sa.Column("source_locators_json", sa.Text(), nullable=True),
        sa.Column("hit_count", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["collection_id"], ["collections.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_run_id"], ["research_runs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_collection_memories_collection_id",
        "collection_memories",
        ["collection_id"],
        unique=False,
    )
    op.create_index(
        "ix_collection_memories_fact_hash",
        "collection_memories",
        ["fact_hash"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_collection_memories_fact_hash", table_name="collection_memories")
    op.drop_index("ix_collection_memories_collection_id", table_name="collection_memories")
    op.drop_table("collection_memories")
