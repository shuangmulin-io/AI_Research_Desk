"""Add memory_edges table for lightweight entity-relation graph overlay.

Revision ID: 0006_add_memory_edges
Revises: 0005_add_collection_version_and_query_cache
Create Date: 2026-12-24
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0006_add_memory_edges"
down_revision: Union[str, None] = "0005_add_collection_version_and_query_cache"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "memory_edges",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("collection_id", sa.String(length=36), nullable=False),
        sa.Column("memory_id", sa.String(length=64), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("subject", sa.String(length=160), nullable=False),
        sa.Column("subject_norm", sa.String(length=160), nullable=False),
        sa.Column("relation", sa.String(length=80), nullable=False),
        sa.Column("object", sa.String(length=200), nullable=False),
        sa.Column("object_norm", sa.String(length=200), nullable=False),
        sa.Column("edge_hash", sa.String(length=64), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["collection_id"], ["collections.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["memory_id"], ["collection_memories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_memory_edges_collection_id"), "memory_edges", ["collection_id"], unique=False)
    op.create_index(op.f("ix_memory_edges_memory_id"), "memory_edges", ["memory_id"], unique=False)
    op.create_index(op.f("ix_memory_edges_document_id"), "memory_edges", ["document_id"], unique=False)
    op.create_index(op.f("ix_memory_edges_subject_norm"), "memory_edges", ["subject_norm"], unique=False)
    op.create_index(op.f("ix_memory_edges_object_norm"), "memory_edges", ["object_norm"], unique=False)
    op.create_index(op.f("ix_memory_edges_edge_hash"), "memory_edges", ["edge_hash"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_memory_edges_edge_hash"), table_name="memory_edges")
    op.drop_index(op.f("ix_memory_edges_object_norm"), table_name="memory_edges")
    op.drop_index(op.f("ix_memory_edges_subject_norm"), table_name="memory_edges")
    op.drop_index(op.f("ix_memory_edges_document_id"), table_name="memory_edges")
    op.drop_index(op.f("ix_memory_edges_memory_id"), table_name="memory_edges")
    op.drop_index(op.f("ix_memory_edges_collection_id"), table_name="memory_edges")
    op.drop_table("memory_edges")
