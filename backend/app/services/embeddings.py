import math
from typing import List, Optional
from app.core.config import settings

class EmbeddingService:
    _local_model = None

    @classmethod
    def get_embedding(cls, text: str) -> List[float]:
        if settings.app_mode == "online" and settings.gemini_api_key:
            try:
                import google.generativeai as genai
                genai.configure(api_key=settings.gemini_api_key)
                result = genai.embed_content(
                    model=f"models/{settings.online_embedding_model}",
                    content=text,
                    task_type="retrieval_query"
                )
                return result["embedding"]
            except Exception:
                pass

        return cls._get_local_embedding(text)

    @classmethod
    def get_embeddings_batch(cls, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []
        
        if settings.app_mode == "online" and settings.gemini_api_key:
            try:
                import google.generativeai as genai
                genai.configure(api_key=settings.gemini_api_key)
                result = genai.embed_content(
                    model=f"models/{settings.online_embedding_model}",
                    content=texts,
                    task_type="retrieval_document"
                )
                return result["embedding"]
            except Exception:
                pass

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

        vector = [0.0] * 128
        words = text.lower().split()
        for w in words:
            idx = abs(hash(w)) % 128
            vector[idx] += 1.0
        norm = math.sqrt(sum(x * x for x in vector)) or 1.0
        return [x / norm for x in vector]

    @staticmethod
    def cosine_similarity(v1: List[float], v2: List[float]) -> float:
        if not v1 or not v2 or len(v1) != len(v2):
            return 0.0
        dot = sum(a * b for a, b in zip(v1, v2))
        norm1 = math.sqrt(sum(a * a for a, b in zip(v1, v2)))
        norm2 = math.sqrt(sum(b * b for a, b in zip(v1, v2)))
        if norm1 == 0 or norm2 == 0:
            return 0.0
        return dot / (norm1 * norm2)
