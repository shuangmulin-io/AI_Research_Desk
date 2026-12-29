"""Add collection version counter and query_cache table.

Revision ID: 0005_add_collection_version_and_query_cache
Revises: 0004_add_binary_chunk_embeddings
Create Date: 2026-12-24
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0005_add_collection_version_and_query_cache"
down_revision: Union[str, None] = "0004_add_binary_chunk_embeddings"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("collections") as batch_op:
        batch_op.add_column(
            sa.Column("version", sa.Integer(), nullable=False, server_default="1")
        )

    op.create_table(
        "query_cache",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("collection_id", sa.String(length=36), nullable=False),
        sa.Column("collection_version", sa.Integer(), nullable=False),
        sa.Column("cache_key", sa.String(length=64), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("mode", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("report_json", sa.Text(), nullable=False),
        sa.Column("hit_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("last_hit_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["collection_id"], ["collections.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_query_cache_collection_id"), "query_cache", ["collection_id"], unique=False
    )
    op.create_index(
        op.f("ix_query_cache_cache_key"), "query_cache", ["cache_key"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_query_cache_cache_key"), table_name="query_cache")
    op.drop_index(op.f("ix_query_cache_collection_id"), table_name="query_cache")
    op.drop_table("query_cache")
    with op.batch_alter_table("collections") as batch_op:
        batch_op.drop_column("version")
