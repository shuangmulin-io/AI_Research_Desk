import datetime
from sqlalchemy import Column, String, Integer, Float, Text, DateTime, ForeignKey, Boolean, LargeBinary
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()

class WorkspaceEntity(Base):
    __tablename__ = "workspaces"
    id = Column(String(36), primary_key=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, default="")
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc))
    
    collections = relationship("CollectionEntity", back_populates="workspace", cascade="all, delete-orphan")

class CollectionEntity(Base):
    __tablename__ = "collections"
    id = Column(String(36), primary_key=True)
    workspace_id = Column(String(36), ForeignKey("workspaces.id"), nullable=False)
    name = Column(String(255), nullable=False)
    description = Column(Text, default="")
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc))
    
    workspace = relationship("WorkspaceEntity", back_populates="collections")
    documents = relationship("DocumentEntity", back_populates="collection", cascade="all, delete-orphan")
    memories = relationship("CollectionMemoryEntity", back_populates="collection", cascade="all, delete-orphan")

class DocumentEntity(Base):
    __tablename__ = "documents"
    id = Column(String(36), primary_key=True)
    collection_id = Column(String(36), ForeignKey("collections.id"), nullable=False)
    filename = Column(String(255), nullable=False)
    content_hash = Column(String(64), nullable=False)
    word_count = Column(Integer, default=0)
    chunk_count = Column(Integer, default=0)
    mime_type = Column(String(50), default="text/plain")
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc))
    
    collection = relationship("CollectionEntity", back_populates="documents")
    chunks = relationship("ChunkEntity", back_populates="document", cascade="all, delete-orphan")

class ChunkEntity(Base):
    __tablename__ = "chunks"
    id = Column(String(36), primary_key=True)
    document_id = Column(String(36), ForeignKey("documents.id"), nullable=False)
    collection_id = Column(String(36), nullable=False, index=True)
    chunk_index = Column(Integer, default=0)
    locator = Column(String(255), nullable=False)
    text = Column(Text, nullable=False)
    metadata_json = Column(Text, default="{}")
    embedding_blob = Column(LargeBinary, nullable=True)
    embedding_model = Column(String(128), nullable=True)
    embedding_dim = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc))
    
    document = relationship("DocumentEntity", back_populates="chunks")

class ResearchRunEntity(Base):
    __tablename__ = "research_runs"
    id = Column(String(36), primary_key=True)
    collection_id = Column(String(36), ForeignKey("collections.id"), nullable=False)
    question = Column(Text, nullable=False)
    status = Column(String(50), default="pending")  # pending, running, completed, failed, cancelled
    report_json = Column(Text, default="{}")
    metrics_json = Column(Text, default="{}")
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc))

    spans = relationship("RunSpanEntity", back_populates="run", cascade="all, delete-orphan")


class RunSpanEntity(Base):
    __tablename__ = "run_spans"
    id = Column(String(64), primary_key=True)
    run_id = Column(String(36), ForeignKey("research_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    parent_span_id = Column(String(64), nullable=True)
    stage = Column(String(64), nullable=False)
    name = Column(String(255), nullable=False)
    start_ms = Column(Integer, default=0)
    end_ms = Column(Integer, default=0)
    duration_ms = Column(Integer, default=0)
    input_tokens = Column(Integer, default=0)
    output_tokens = Column(Integer, default=0)
    estimated_cost_usd = Column(Float, default=0.0)
    model = Column(String(128), default="")
    status = Column(String(32), default="ok")
    error_message = Column(Text, default="")
    attributes_json = Column(Text, default="{}")
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc))

    run = relationship("ResearchRunEntity", back_populates="spans")


class CollectionMemoryEntity(Base):
    __tablename__ = "collection_memories"
    id = Column(String(64), primary_key=True)
    collection_id = Column(String(36), ForeignKey("collections.id", ondelete="CASCADE"), nullable=False, index=True)
    source_run_id = Column(String(36), ForeignKey("research_runs.id", ondelete="SET NULL"), nullable=True)
    fact_text = Column(Text, nullable=False)
    fact_hash = Column(String(64), nullable=False, index=True)
    claim_type = Column(String(64), default="source_fact")
    confidence = Column(Float, default=1.0)
    verification_notes = Column(Text, default="")
    source_document_ids_json = Column(Text, default="[]")
    source_locators_json = Column(Text, default="[]")
    hit_count = Column(Integer, default=1)
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc))

    collection = relationship("CollectionEntity", back_populates="memories")
