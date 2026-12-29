import asyncio
import hashlib
import logging
import math
from typing import List, Optional, Sequence, Tuple
import numpy as np
from app.core.config import settings
from app.services.secrets import redact_sensitive_text
from app.services.web_search import PinnedOpenAICompatHTTPTransport

logger = logging.getLogger(__name__)

DEFAULT_EMBED_BATCH_SIZE = 64


def pack_embedding_f32(vector: Sequence[float]) -> Optional[bytes]:
    """Packs a float sequence into compact little-endian float32 bytes."""
    if not vector:
        return None
    return np.asarray(vector, dtype="<f4").tobytes()


def unpack_embedding_f32(blob: Optional[bytes]) -> np.ndarray:
    """Zero-copy unpack of little-endian float32 bytes into a NumPy array."""
    if not blob:
        return np.empty((0,), dtype=np.float32)
    return np.frombuffer(blob, dtype="<f4")


def cosine_similarities_batch(query_vec: Sequence[float], matrix: np.ndarray) -> np.ndarray:
    """Vectorized cosine similarity between query_vec (D,) and matrix (N, D)."""
    if matrix.size == 0 or not query_vec:
        return np.empty((0,), dtype=np.float32)
    q = np.asarray(query_vec, dtype=np.float32)
    q_norm = float(np.linalg.norm(q))
    if q_norm == 0.0:
        return np.zeros((matrix.shape[0],), dtype=np.float32)
    row_norms = np.linalg.norm(matrix, axis=1)
    denom = row_norms * q_norm
    dots = matrix @ q
    scores = np.zeros((matrix.shape[0],), dtype=np.float32)
    valid = denom > 0.0
    scores[valid] = dots[valid] / denom[valid]
    return scores


class EmbeddingService:
    _local_model = None

    @classmethod
    def _use_openai_compat_embeddings(cls) -> bool:
        return (
            settings.app_mode == "openai_compatible"
            and bool(settings.openai_compat_base_url)
            and bool(settings.openai_compat_embedding_model)
        )

    @classmethod
    def _openai_compat_embed_headers(cls) -> dict:
        headers = {"Content-Type": "application/json"}
        if settings.openai_compat_api_key:
            headers["Authorization"] = f"Bearer {settings.openai_compat_api_key}"
        return headers

    @classmethod
    def get_active_embedding_model(cls) -> str:
        if settings.app_mode == "online" and settings.gemini_api_key:
            return settings.online_embedding_model
        if cls._use_openai_compat_embeddings():
            return settings.openai_compat_embedding_model
        if cls._local_model == "fallback":
            return "hash_fallback_128"
        return settings.local_embedding_model

    @classmethod
    def get_expected_embedding_model_and_dim(cls) -> Tuple[str, int]:
        if settings.app_mode == "online" and settings.gemini_api_key:
            expected_dim = 3072 if "001" in settings.online_embedding_model else 0
            return settings.online_embedding_model, expected_dim
        if cls._use_openai_compat_embeddings():
            return settings.openai_compat_embedding_model, 0
        if cls._local_model == "fallback":
            return "hash_fallback_128", 128
        expected_dim = 384 if "MiniLM" in settings.local_embedding_model else 0
        return settings.local_embedding_model, expected_dim

    @classmethod
    def get_embedding(cls, text: str, task_type: str = "RETRIEVAL_QUERY") -> List[float]:
        if settings.app_mode == "online" and settings.gemini_api_key:
            try:
                from google import genai
                from google.genai import types

                client = genai.Client(api_key=settings.gemini_api_key)
                result = client.models.embed_content(
                    model=settings.online_embedding_model,
                    contents=text,
                    config=types.EmbedContentConfig(task_type=task_type),
                )
                if result.embeddings:
                    return list(result.embeddings[0].values)
            except Exception as e:
                logger.warning("Gemini embedding failed, falling back to local embeddings: %s", e)

        if cls._use_openai_compat_embeddings():
            try:
                import httpx

                url = f"{settings.openai_compat_base_url.rstrip('/')}/embeddings"
                with httpx.Client(timeout=30.0, trust_env=False) as client:
                    resp = client.post(
                        url,
                        headers=cls._openai_compat_embed_headers(),
                        json={"model": settings.openai_compat_embedding_model, "input": text},
                    )
                    resp.raise_for_status()
                    data = resp.json().get("data") or []
                    if data and data[0].get("embedding"):
                        return list(data[0]["embedding"])
            except Exception as e:
                logger.warning("OpenAI-compatible embedding failed, falling back to local: %s", redact_sensitive_text(str(e)))

        return cls._get_local_embedding(text)

    @classmethod
    def get_embeddings_batch(
        cls,
        texts: List[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> List[List[float]]:
        if not texts:
            return []

        if settings.app_mode == "online" and settings.gemini_api_key:
            try:
                from google import genai
                from google.genai import types

                client = genai.Client(api_key=settings.gemini_api_key)
                result = client.models.embed_content(
                    model=settings.online_embedding_model,
                    contents=texts,
                    config=types.EmbedContentConfig(task_type=task_type),
                )
                if result.embeddings:
                    return [list(e.values) for e in result.embeddings]
            except Exception as e:
                logger.warning("Gemini batch embedding failed, falling back to local embeddings: %s", e)

        return cls._get_local_embeddings_sync(texts)

    @classmethod
    async def get_embedding_async(cls, text: str, task_type: str = "RETRIEVAL_QUERY") -> List[float]:
        if settings.app_mode == "online" and settings.gemini_api_key:
            try:
                from google import genai
                from google.genai import types

                client = genai.Client(api_key=settings.gemini_api_key)
                result = await client.aio.models.embed_content(
                    model=settings.online_embedding_model,
                    contents=text,
                    config=types.EmbedContentConfig(task_type=task_type),
                )
                if result.embeddings:
                    return list(result.embeddings[0].values)
            except Exception as e:
                logger.warning("Gemini async embedding failed, falling back to local embeddings: %s", e)

        return await asyncio.to_thread(cls._get_local_embedding, text)

    @classmethod
    async def get_embeddings_batch_with_meta_async(
        cls,
        texts: List[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
        batch_size: int = DEFAULT_EMBED_BATCH_SIZE,
    ) -> Tuple[List[List[float]], str, int]:
        if not texts:
            return [], cls.get_active_embedding_model(), 0

        if settings.app_mode == "online" and settings.gemini_api_key:
            try:
                from google import genai
                from google.genai import types

                client = genai.Client(api_key=settings.gemini_api_key)
                step = max(1, batch_size)
                all_vectors: List[List[float]] = []
                for start in range(0, len(texts), step):
                    batch = texts[start : start + step]
                    result = await client.aio.models.embed_content(
                        model=settings.online_embedding_model,
                        contents=batch,
                        config=types.EmbedContentConfig(task_type=task_type),
                    )
                    if result.embeddings:
                        all_vectors.extend([list(e.values) for e in result.embeddings])
                if len(all_vectors) == len(texts) and all_vectors:
                    dim = len(all_vectors[0]) if all_vectors[0] else 0
                    return all_vectors, settings.online_embedding_model, dim
            except Exception as e:
                logger.warning("Gemini async batch embedding failed, falling back to local embeddings: %s", e)

        if cls._use_openai_compat_embeddings():
            try:
                import httpx

                url = f"{settings.openai_compat_base_url.rstrip('/')}/embeddings"
                step = max(1, batch_size)
                all_vectors: List[List[float]] = []
                async with httpx.AsyncClient(
                    timeout=60.0,
                    trust_env=False,
                    transport=PinnedOpenAICompatHTTPTransport(),
                ) as client:
                    for start in range(0, len(texts), step):
                        batch = texts[start : start + step]
                        resp = await client.post(
                            url,
                            headers=cls._openai_compat_embed_headers(),
                            json={
                                "model": settings.openai_compat_embedding_model,
                                "input": batch,
                            },
                        )
                        resp.raise_for_status()
                        rows = sorted(
                            resp.json().get("data") or [],
                            key=lambda item: item.get("index", 0),
                        )
                        all_vectors.extend([list(item["embedding"]) for item in rows])
                if len(all_vectors) == len(texts) and all_vectors:
                    dim = len(all_vectors[0]) if all_vectors[0] else 0
                    return all_vectors, settings.openai_compat_embedding_model, dim
            except Exception as e:
                logger.warning("OpenAI-compatible async batch embedding failed, falling back to local: %s", redact_sensitive_text(str(e)))

        vectors = await asyncio.to_thread(cls._get_local_embeddings_sync, texts)
        actual_model = "hash_fallback_128" if cls._local_model == "fallback" else settings.local_embedding_model
        actual_dim = len(vectors[0]) if vectors and vectors[0] else 0
        return vectors, actual_model, actual_dim

    @classmethod
    async def get_embeddings_batch_async(
        cls,
        texts: List[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> List[List[float]]:
        vectors, _, _ = await cls.get_embeddings_batch_with_meta_async(
            texts, task_type=task_type
        )
        return vectors

    @classmethod
    def _get_local_embeddings_sync(cls, texts: List[str]) -> List[List[float]]:
        return [cls._get_local_embedding(t) for t in texts]

    @classmethod
    def _get_local_embedding(cls, text: str) -> List[float]:
        if cls._local_model is None:
            try:
                from sentence_transformers import SentenceTransformer

                cls._local_model = SentenceTransformer(settings.local_embedding_model)
            except Exception:
                cls._local_model = "fallback"

        if cls._local_model != "fallback":
            emb = cls._local_model.encode(text, normalize_embeddings=True)
            return emb.tolist()

        # Deterministic SHA-256 hashing fallback (stable across restarts)
        vector = [0.0] * 128
        for w in text.lower().split():
            digest = hashlib.sha256(w.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "big") % 128
            vector[idx] += 1.0
        norm = math.sqrt(sum(x * x for x in vector)) or 1.0
        return [x / norm for x in vector]

    @staticmethod
    def cosine_similarity(v1: List[float], v2: List[float]) -> float:
        if not v1 or not v2 or len(v1) != len(v2):
            return 0.0
        dot = sum(a * b for a, b in zip(v1, v2))
        norm1 = math.sqrt(sum(a * a for a in v1))
        norm2 = math.sqrt(sum(b * b for b in v2))
        if norm1 == 0 or norm2 == 0:
            return 0.0
        return dot / (norm1 * norm2)
