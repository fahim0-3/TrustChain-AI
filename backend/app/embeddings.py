"""MiniLM ONNX adapter. Failures are explicit and leave lexical search usable."""
import logging
import os
from functools import lru_cache

logger = logging.getLogger(__name__)
MODEL_NAME = os.getenv("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")


@lru_cache(maxsize=1)
def model():
    from fastembed import TextEmbedding
    return TextEmbedding(model_name=MODEL_NAME, cache_dir="/root/.cache/huggingface")


def embed_texts(texts: list[str]) -> list[list[float]] | None:
    if not texts or os.getenv("EMBEDDINGS_ENABLED", "true").lower() != "true":
        return None
    try:
        vectors = model().embed(texts)
        result = [vector.tolist() for vector in vectors]
        if any(len(vector) != 384 for vector in result):
            raise ValueError("Embedding model must produce 384 dimensions")
        return result
    except (OSError, RuntimeError, ValueError, ImportError) as error:
        logger.warning("Embedding unavailable: %s", type(error).__name__)
        return None
