import datetime
from sqlalchemy import Column, String, Integer, Float, Text, DateTime, ForeignKey, Boolean, LargeBinary
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()

class UserEntity(Base):
    __tablename__ = "users"
    id = Column(String(36), primary_key=True)
    username = Column(String(64), nullable=False, unique=True, index=True)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(16), nullable=False, default="user")  # admin, user, guest
    is_guest = Column(Boolean, nullable=False, default=False, server_default="0")
    expires_at = Column(DateTime, nullable=True, index=True)
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc))

    sessions = relationship("UserSessionEntity", back_populates="user", cascade="all, delete-orphan")
    workspaces = relationship("WorkspaceEntity", back_populates="owner")


class UserSessionEntity(Base):
    __tablename__ = "user_sessions"
    id = Column(String(64), primary_key=True)  # SHA-256 hex digest of raw opaque session token
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    expires_at = Column(DateTime, nullable=False, index=True)
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc))
    last_seen_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc))

    user = relationship("UserEntity", back_populates="sessions")


class WorkspaceEntity(Base):
    __tablename__ = "workspaces"
    id = Column(String(36), primary_key=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, default="")
    owner_id = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    is_demo_public = Column(Boolean, nullable=False, default=False, server_default="0")
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc))
    
    owner = relationship("UserEntity", back_populates="workspaces")
    collections = relationship("CollectionEntity", back_populates="workspace", cascade="all, delete-orphan")

class CollectionEntity(Base):
    __tablename__ = "collections"
    id = Column(String(36), primary_key=True)
    workspace_id = Column(String(36), ForeignKey("workspaces.id"), nullable=False)
    name = Column(String(255), nullable=False)
    description = Column(Text, default="")
    version = Column(Integer, nullable=False, default=1, server_default="1")
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc))
    
    workspace = relationship("WorkspaceEntity", back_populates="collections")
    documents = relationship("DocumentEntity", back_populates="collection", cascade="all, delete-orphan")
    memories = relationship("CollectionMemoryEntity", back_populates="collection", cascade="all, delete-orphan")
    memory_edges = relationship("MemoryEdgeEntity", back_populates="collection", cascade="all, delete-orphan")
    query_caches = relationship("QueryCacheEntity", back_populates="collection", cascade="all, delete-orphan")
    runs = relationship("ResearchRunEntity", back_populates="collection", cascade="all, delete-orphan")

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

    collection = relationship("CollectionEntity", back_populates="runs")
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
    edges = relationship("MemoryEdgeEntity", back_populates="memory", cascade="all, delete-orphan")


class MemoryEdgeEntity(Base):
    __tablename__ = "memory_edges"
    id = Column(String(64), primary_key=True)
    collection_id = Column(String(36), ForeignKey("collections.id", ondelete="CASCADE"), nullable=False, index=True)
    memory_id = Column(String(64), ForeignKey("collection_memories.id", ondelete="CASCADE"), nullable=False, index=True)
    document_id = Column(String(36), nullable=False, index=True)
    subject = Column(String(160), nullable=False)
    subject_norm = Column(String(160), nullable=False, index=True)
    relation = Column(String(80), nullable=False)
    object = Column(String(200), nullable=False)
    object_norm = Column(String(200), nullable=False, index=True)
    edge_hash = Column(String(64), nullable=False, index=True)
    confidence = Column(Float, default=1.0)
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc))

    collection = relationship("CollectionEntity", back_populates="memory_edges")
    memory = relationship("CollectionMemoryEntity", back_populates="edges")


class QueryCacheEntity(Base):
    __tablename__ = "query_cache"
    id = Column(String(64), primary_key=True)
    collection_id = Column(String(36), ForeignKey("collections.id", ondelete="CASCADE"), nullable=False, index=True)
    collection_version = Column(Integer, nullable=False, default=1)
    cache_key = Column(String(64), nullable=False, index=True)
    question = Column(Text, nullable=False)
    mode = Column(String(32), nullable=False, default="detailed")
    model = Column(String(128), nullable=False, default="")
    report_json = Column(Text, nullable=False)
    hit_count = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc))
    last_hit_at = Column(DateTime, nullable=True)

    collection = relationship("CollectionEntity", back_populates="query_caches")
