import datetime
import hashlib
import re
import uuid
from collections import defaultdict
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import MemoryEdgeEntity

MAX_EDGES_PER_COLLECTION = 600
MAX_TRIPLES_PER_CLAIM = 3

_STOP_WORDS = frozenset({
    "the", "and", "for", "with", "what", "are", "that", "from", "this",
    "does", "how", "when", "where", "which", "who", "into", "about",
    "your", "our", "their", "has", "have", "had", "was", "were", "will",
    "can", "could", "should", "would", "not", "but", "all", "any", "applies",
})

# Ordered longest-first so multi-word predicates match cleanly before single verbs.
_RELATION_PHRASES = (
    "is replaced by",
    "was replaced by",
    "is governed by",
    "is managed by",
    "is powered by",
    "is capped at",
    "is limited to",
    "depends on",
    "integrates with",
    "connects to",
    "runs on",
    "built on",
    "maps to",
    "belongs to",
    "applies to",
    "relies on",
    "requires",
    "enforces",
    "supersedes",
    "replaces",
    "supports",
    "uses",
    "provides",
    "limits",
    "caps",
    "contains",
    "includes",
    "owns",
    "targets",
    "costs",
    "charges",
    "guarantees",
    "sets",
    "allows",
    "blocks",
    "has",
    "is",
)

_RELATION_RE = re.compile(
    r"^(?P<subj>.+?)\s+(?P<rel>"
    + "|".join(re.escape(p) for p in _RELATION_PHRASES)
    + r")\s+(?P<obj>.+)$",
    re.IGNORECASE,
)

_LEADING_PREAMBLE_RE = re.compile(
    r"^(?:according to [^,]+,\s*|in [^,]+,\s*|note that\s+|per [^,]+,\s*)",
    re.IGNORECASE,
)


def normalize_entity(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "").strip().lower()).strip(".,;:!?\"'()")
    for prefix in ("the ", "a ", "an "):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix) :].strip()
    return cleaned[:160]


def _clean_span(text: str, max_chars: int) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "").strip()).strip(".,;:!?\"'()")
    for prefix in ("the ", "a ", "an "):
        if cleaned.lower().startswith(prefix) and len(cleaned) > len(prefix) + 2:
            cleaned = cleaned[len(prefix) :].strip()
    return cleaned[:max_chars].strip()


def _entity_tokens(text: str) -> Set[str]:
    return {
        t
        for t in re.findall(r"[a-z0-9]{2,}", (text or "").lower())
        if t not in _STOP_WORDS
    }


def compute_edge_hash(
    subject_norm: str, relation: str, object_norm: str, document_id: str
) -> str:
    raw = f"{subject_norm}|{relation.lower()}|{object_norm}|{document_id}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def extract_triples_from_claim(fact_text: str) -> List[Tuple[str, str, str]]:
    """Deterministically extracts up to MAX_TRIPLES_PER_CLAIM (subject, relation, object) triples."""
    if not fact_text or not fact_text.strip():
        return []

    clauses = re.split(r"(?<=[.!?])\s+|;\s+", fact_text.strip())
    triples: List[Tuple[str, str, str]] = []
    seen = set()

    for clause in clauses:
        cleaned_clause = _LEADING_PREAMBLE_RE.sub("", clause.strip()).strip(" .,;:")
        if len(cleaned_clause) < 8:
            continue
        match = _RELATION_RE.match(cleaned_clause)
        if not match:
            continue

        subj = _clean_span(match.group("subj"), 120)
        rel = re.sub(r"\s+", " ", match.group("rel").strip().lower())
        obj = _clean_span(match.group("obj"), 180)

        subj_norm = normalize_entity(subj)
        obj_norm = normalize_entity(obj)
        if not subj_norm or not obj_norm or subj_norm == obj_norm:
            continue
        if not _entity_tokens(subj_norm) or not _entity_tokens(obj_norm):
            continue
        if len(subj.split()) > 10 or len(obj.split()) > 16:
            continue

        key = (subj_norm, rel, obj_norm)
        if key in seen:
            continue
        seen.add(key)
        triples.append((subj, rel, obj))
        if len(triples) >= MAX_TRIPLES_PER_CLAIM:
            break

    return triples


class GraphMemoryService:
    """Lightweight SQLite entity-relation graph overlay bound to verified collection memories."""

    @staticmethod
    def entity_to_dict(row: MemoryEdgeEntity) -> Dict[str, Any]:
        return {
            "id": row.id,
            "collection_id": row.collection_id,
            "memory_id": row.memory_id,
            "document_id": row.document_id,
            "subject": row.subject,
            "subject_norm": row.subject_norm,
            "relation": row.relation,
            "object": row.object,
            "object_norm": row.object_norm,
            "confidence": float(row.confidence or 0.0),
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }

    @classmethod
    async def store_edges_for_memory(
        cls,
        session: AsyncSession,
        collection_id: str,
        memory_id: str,
        document_ids: List[str],
        fact_text: str,
        confidence: float,
    ) -> int:
        if not document_ids or not fact_text:
            return 0
        triples = extract_triples_from_claim(fact_text)
        if not triples:
            return 0

        now = datetime.datetime.now(datetime.timezone.utc)
        stored = 0
        for subj, rel, obj in triples:
            subj_norm = normalize_entity(subj)
            obj_norm = normalize_entity(obj)
            for doc_id in dict.fromkeys(document_ids):
                if not doc_id:
                    continue
                ehash = compute_edge_hash(subj_norm, rel, obj_norm, doc_id)
                existing = (
                    await session.execute(
                        select(MemoryEdgeEntity).where(
                            MemoryEdgeEntity.collection_id == collection_id,
                            MemoryEdgeEntity.edge_hash == ehash,
                        )
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    existing.confidence = max(float(existing.confidence or 0.0), float(confidence))
                    existing.memory_id = memory_id
                else:
                    session.add(
                        MemoryEdgeEntity(
                            id=f"edg_{uuid.uuid4().hex[:12]}",
                            collection_id=collection_id,
                            memory_id=memory_id,
                            document_id=doc_id,
                            subject=subj,
                            subject_norm=subj_norm,
                            relation=rel,
                            object=obj,
                            object_norm=obj_norm,
                            edge_hash=ehash,
                            confidence=float(confidence),
                            created_at=now,
                        )
                    )
                stored += 1

        if stored > 0:
            await session.flush()
            all_edges = (
                await session.execute(
                    select(MemoryEdgeEntity)
                    .where(MemoryEdgeEntity.collection_id == collection_id)
                    .order_by(
                        MemoryEdgeEntity.confidence.asc(),
                        MemoryEdgeEntity.created_at.asc(),
                    )
                )
            ).scalars().all()
            excess = len(all_edges) - MAX_EDGES_PER_COLLECTION
            if excess > 0:
                for row in all_edges[:excess]:
                    await session.delete(row)

        return stored

    @classmethod
    async def traverse_for_question(
        cls,
        session: AsyncSession,
        collection_id: str,
        question: str,
        max_hops: int = 2,
        limit: int = 8,
    ) -> List[Dict[str, Any]]:
        """Cycle-safe 1–2 hop BFS over verified memory_edges seeded from question tokens."""
        rows = (
            await session.execute(
                select(MemoryEdgeEntity).where(
                    MemoryEdgeEntity.collection_id == collection_id
                )
            )
        ).scalars().all()
        if not rows:
            return []

        q_tokens = _entity_tokens(question)
        if not q_tokens:
            return []

        # Build undirected adjacency list: node_norm -> list of (edge, neighbor_norm, forward)
        adj: Dict[str, List[Tuple[MemoryEdgeEntity, str, bool]]] = defaultdict(list)
        node_labels: Dict[str, str] = {}
        for edge in rows:
            node_labels.setdefault(edge.subject_norm, edge.subject)
            node_labels.setdefault(edge.object_norm, edge.object)
            adj[edge.subject_norm].append((edge, edge.object_norm, True))
            adj[edge.object_norm].append((edge, edge.subject_norm, False))

        # Score seed entities by overlap with question tokens
        seed_scores: List[Tuple[float, str]] = []
        for node_norm in adj.keys():
            nt = _entity_tokens(node_norm)
            if not nt:
                continue
            inter = len(q_tokens & nt)
            if inter > 0:
                # Favor exact / high-coverage entity matches
                score = (inter / len(nt)) + (0.25 * inter)
                seed_scores.append((score, node_norm))
        if not seed_scores:
            return []

        seed_scores.sort(key=lambda x: x[0], reverse=True)
        top_seeds = seed_scores[:8]

        paths: Dict[str, Dict[str, Any]] = {}
        max_evaluated_two_hop = 500
        evaluated_two_hop = 0

        def _fmt_edge(edge: MemoryEdgeEntity) -> str:
            return f"{edge.subject} --[{edge.relation}]--> {edge.object}"

        for seed_score, seed in top_seeds:
            # 1-hop traversal
            for e1, nbr1, _ in adj[seed]:
                if nbr1 == seed:
                    continue
                summary1 = _fmt_edge(e1)
                score1 = seed_score + float(e1.confidence or 0.0) * 0.4
                prev = paths.get(summary1)
                if prev is None or score1 > prev["score"]:
                    paths[summary1] = {
                        "hops": 1,
                        "summary": summary1,
                        "entities": [e1.subject, e1.object],
                        "bridge": None,
                        "document_ids": [e1.document_id],
                        "confidence": float(e1.confidence or 0.0),
                        "score": round(score1, 4),
                    }

                if max_hops < 2 or evaluated_two_hop >= max_evaluated_two_hop:
                    continue

                # 2-hop traversal (cycle-safe, bounded)
                for e2, nbr2, _ in adj[nbr1]:
                    if evaluated_two_hop >= max_evaluated_two_hop:
                        break
                    if e2.id == e1.id or nbr2 in (seed, nbr1):
                        continue
                    evaluated_two_hop += 1
                    doc_ids = list(dict.fromkeys([e1.document_id, e2.document_id]))
                    cross_doc_bonus = 0.6 if len(doc_ids) > 1 else 0.0
                    # Bonus if the far end also touches question tokens
                    nbr2_bonus = 0.4 if (q_tokens & _entity_tokens(nbr2)) else 0.0
                    bridge_label = node_labels.get(nbr1, nbr1)
                    summary2 = f"{_fmt_edge(e1)} | {_fmt_edge(e2)}"
                    score2 = (
                        seed_score
                        + ((float(e1.confidence or 0.0) + float(e2.confidence or 0.0)) * 0.25)
                        + cross_doc_bonus
                        + nbr2_bonus
                    )
                    prev2 = paths.get(summary2)
                    if prev2 is None or score2 > prev2["score"]:
                        paths[summary2] = {
                            "hops": 2,
                            "summary": summary2,
                            "entities": [
                                node_labels.get(seed, seed),
                                bridge_label,
                                node_labels.get(nbr2, nbr2),
                            ],
                            "bridge": bridge_label,
                            "document_ids": doc_ids,
                            "confidence": round(
                                min(float(e1.confidence or 0.0), float(e2.confidence or 0.0)), 4
                            ),
                            "score": round(score2, 4),
                        }

        ranked = sorted(
            paths.values(),
            key=lambda p: (p["score"], p["hops"], p["confidence"]),
            reverse=True,
        )
        return ranked[: max(1, limit)]

    @classmethod
    async def get_collection_graph(
        cls,
        session: AsyncSession,
        collection_id: str,
        query: Optional[str] = None,
        limit: int = 200,
    ) -> Dict[str, Any]:
        rows = (
            await session.execute(
                select(MemoryEdgeEntity)
                .where(MemoryEdgeEntity.collection_id == collection_id)
                .order_by(MemoryEdgeEntity.confidence.desc(), MemoryEdgeEntity.created_at.desc())
                .limit(max(1, min(MAX_EDGES_PER_COLLECTION, limit)))
            )
        ).scalars().all()

        degrees: Dict[str, int] = defaultdict(int)
        labels: Dict[str, str] = {}
        for r in rows:
            labels.setdefault(r.subject_norm, r.subject)
            labels.setdefault(r.object_norm, r.object)
            degrees[r.subject_norm] += 1
            degrees[r.object_norm] += 1

        nodes = [
            {"id": nid, "label": labels[nid], "degree": deg}
            for nid, deg in sorted(degrees.items(), key=lambda x: x[1], reverse=True)
        ]

        matched_paths: List[Dict[str, Any]] = []
        if query and query.strip():
            matched_paths = await cls.traverse_for_question(
                session, collection_id, query.strip(), max_hops=2, limit=8
            )

        return {
            "collection_id": collection_id,
            "node_count": len(nodes),
            "edge_count": len(rows),
            "nodes": nodes,
            "edges": [cls.entity_to_dict(r) for r in rows],
            "matched_paths": matched_paths,
        }

    @classmethod
    async def invalidate_for_document(
        cls,
        session: AsyncSession,
        collection_id: str,
        document_id: str,
    ) -> int:
        res = await session.execute(
            delete(MemoryEdgeEntity).where(
                MemoryEdgeEntity.collection_id == collection_id,
                MemoryEdgeEntity.document_id == document_id,
            )
        )
        return int(res.rowcount or 0)

    @classmethod
    async def clear_collection_graph(
        cls,
        session: AsyncSession,
        collection_id: str,
    ) -> int:
        res = await session.execute(
            delete(MemoryEdgeEntity).where(
                MemoryEdgeEntity.collection_id == collection_id
            )
        )
        return int(res.rowcount or 0)
