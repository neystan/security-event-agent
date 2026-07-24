"""本地轻量嵌入模型的延迟加载封装。"""

from collections.abc import Callable
from typing import Any


def _load_sentence_transformer(model_name: str) -> Any:
    """在首次实际编码时加载指定的本地 SentenceTransformer 模型。"""
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(model_name)


class LocalEmbeddingModel:
    """按需加载并使用本地嵌入模型生成归一化向量。"""

    def __init__(self, model_name: str, loader: Callable[[str], Any] | None = None) -> None:
        """保存模型名称，不在构造阶段下载或加载模型权重。"""
        self._model_name = model_name
        self._loader = loader or _load_sentence_transformer
        self._model: Any | None = None

    def encode(self, texts: list[str]) -> list[list[float]]:
        """把文本编码为归一化浮点向量列表。"""
        if self._model is None:
            self._model = self._loader(self._model_name)
        vectors = self._model.encode(texts, normalize_embeddings=True)
        return [[float(value) for value in vector] for vector in vectors]
