import asyncio
import hashlib
import logging
import math
from typing import List
from app.core.config import settings

logger = logging.getLogger(__name__)


class EmbeddingService:
    _local_model = None

    @classmethod
    def get_active_embedding_model(cls) -> str:
        if settings.app_mode == "online" and settings.gemini_api_key:
            return settings.online_embedding_model
        if cls._local_model == "fallback":
            return "hash_fallback_128"
        return settings.local_embedding_model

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
    async def get_embeddings_batch_async(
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
                result = await client.aio.models.embed_content(
                    model=settings.online_embedding_model,
                    contents=texts,
                    config=types.EmbedContentConfig(task_type=task_type),
                )
                if result.embeddings:
                    return [list(e.values) for e in result.embeddings]
            except Exception as e:
                logger.warning("Gemini async batch embedding failed, falling back to local embeddings: %s", e)

        return await asyncio.to_thread(cls._get_local_embeddings_sync, texts)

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
