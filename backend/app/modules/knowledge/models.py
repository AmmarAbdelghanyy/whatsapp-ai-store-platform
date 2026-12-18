import uuid
from enum import StrEnum

from pgvector.sqlalchemy import Vector
from sqlalchemy import Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.orm import (
    Base,
    CreatedAt,
    StoreScoped,
    Timestamps,
    UUIDPrimaryKey,
    check_in,
    same_store_fk,
    tenant_table_args,
)

# Set by the embedding model. bge-m3 and Qwen3-Embedding-0.6B both produce 1024 numbers.
# Changing the model to one with another size needs a migration and re-embedding every chunk.
EMBEDDING_DIMENSIONS = 1024


class KnowledgeKind(StrEnum):
    SHIPPING_POLICY = "shipping_policy"
    RETURN_POLICY = "return_policy"
    FAQ = "faq"
    STORE_INFO = "store_info"
    OTHER = "other"


class KnowledgeDocument(UUIDPrimaryKey, StoreScoped, Timestamps, Base):
    """Text the owner writes in the dashboard. Never prices or stock (SRS 5.3)."""

    __tablename__ = "knowledge_documents"

    kind: Mapped[str]
    title: Mapped[str]
    content: Mapped[str]
    is_active: Mapped[bool] = mapped_column(default=True, server_default="true")

    __table_args__ = tenant_table_args(
        check_in("kind", KnowledgeKind, name="kind_valid"),
        referenced=True,
    )


class KnowledgeChunk(UUIDPrimaryKey, StoreScoped, CreatedAt, Base):
    __tablename__ = "knowledge_chunks"

    document_id: Mapped[uuid.UUID]
    chunk_index: Mapped[int]
    content: Mapped[str]
    # Empty until the embedding job has run.
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIMENSIONS))

    __table_args__ = tenant_table_args(
        same_store_fk("document_id", "knowledge_documents", ondelete="CASCADE"),
        UniqueConstraint("document_id", "chunk_index"),
        Index(
            "ix_knowledge_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )
