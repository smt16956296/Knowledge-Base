"""Custom Chinese embedding function using fastembed (ONNX, no PyTorch)."""

from chromadb.api.types import Documents, EmbeddingFunction, Embeddings
from fastembed import TextEmbedding


class ChineseEmbedding(EmbeddingFunction):
    """Chinese-optimized embedding via fastembed + BGE.

    Lightweight — uses ONNX runtime, no PyTorch dependency.
    Model: BAAI/bge-small-zh-v1.5 (512-dim, ~33 MB).
    """

    def __init__(self, model_name: str = "BAAI/bge-small-zh-v1.5"):
        self._model = TextEmbedding(model_name)

    def __call__(self, input: Documents) -> Embeddings:
        return list(self._model.embed(input))
