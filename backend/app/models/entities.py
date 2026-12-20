import datetime
from sqlalchemy import Column, String, Integer, Float, Text, DateTime, ForeignKey, Boolean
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
