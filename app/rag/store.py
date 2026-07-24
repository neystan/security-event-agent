"""使用嵌入式 Chroma 持久化和查询完整 RAG 攻击卡。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import chromadb
from chromadb.config import Settings as ChromaSettings
from chromadb.errors import NotFoundError

from app.rag.schemas import AttackCard, RetrievedAttackCard


_COLLECTION_NAME = "attack_cards"
_MAX_RETRIEVAL_LIMIT = 3


class EmbeddingFunction(Protocol):
    """定义攻击卡存储依赖的最小嵌入接口。"""

    def encode(self, texts: list[str]) -> list[list[float]]:
        """将给定文本转换为同维度的浮点向量。"""


@dataclass(frozen=True)
class EventFilters:
    """表示用于缩小攻击卡检索范围的事件元数据。"""

    category: str
    log_source: str


class AttackCardStore:
    """封装每卡一个文档和一个向量的 Chroma 本地集合。"""

    def __init__(self, store_path: Path, embedding_function: EmbeddingFunction, pack_version: str = "rag-pack-v1") -> None:
        """初始化本地 Chroma 客户端，但不触发任何默认嵌入模型。"""
        self._embedding_function = embedding_function
        self._pack_version = pack_version
        self._client = chromadb.PersistentClient(
            path=str(store_path),
            settings=ChromaSettings(anonymized_telemetry=False),
        )

    def rebuild(self, cards: list[AttackCard]) -> int:
        """用当前完整攻击卡替换本地 Chroma 集合内容。"""
        try:
            self._client.delete_collection(_COLLECTION_NAME)
        except NotFoundError:
            pass
        collection = self._client.get_or_create_collection(_COLLECTION_NAME, embedding_function=None)
        documents = [card.retrieval_text() for card in cards]
        collection.add(
            ids=[card.card_id for card in cards],
            documents=documents,
            embeddings=self._embedding_function.encode(documents),
            metadatas=[self._build_metadata(card) for card in cards],
        )
        return len(cards)

    def query(
        self,
        query_vector: list[float],
        filters: EventFilters,
        limit: int = _MAX_RETRIEVAL_LIMIT,
    ) -> list[RetrievedAttackCard]:
        """按事件类别和日志来源过滤后最多返回三张完整攻击卡。"""
        collection = self._client.get_collection(_COLLECTION_NAME, embedding_function=None)
        result = collection.query(
            query_embeddings=[query_vector],
            n_results=min(limit, _MAX_RETRIEVAL_LIMIT),
            where={
                "$and": [
                    {"attack_category": filters.category},
                    {"log_sources": filters.log_source},
                ]
            },
            include=["metadatas", "distances"],
        )
        metadata_rows = result.get("metadatas") or [[]]
        distance_rows = result.get("distances") or [[]]
        return [
            self._to_retrieved_card(metadata, distance, filters)
            for metadata, distance in zip(metadata_rows[0], distance_rows[0], strict=True)
        ]

    def list_card_ids(self) -> set[str]:
        """读取当前本地集合中的攻击卡编号，用于生成离线构建差异。"""
        try:
            collection = self._client.get_collection(_COLLECTION_NAME, embedding_function=None)
        except NotFoundError:
            return set()
        result = collection.get(include=[])
        return set(result["ids"])

    def _build_metadata(self, card: AttackCard) -> dict[str, str]:
        """生成 Chroma 可过滤的扁平元数据和完整卡片 JSON。"""
        return {
            "card_id": card.card_id,
            "attack_category": card.attack_category,
            "log_sources": card.applicable_log_sources[0],
            "attack_techniques": "；".join(card.attack_techniques),
            "pack_version": self._pack_version,
            "card_payload": json.dumps(card.model_dump(by_alias=True, mode="json"), ensure_ascii=False),
        }

    def _to_retrieved_card(
        self,
        metadata: dict[str, Any],
        distance: float,
        filters: EventFilters,
    ) -> RetrievedAttackCard:
        """将 Chroma 元数据和距离还原为完整可追溯攻击卡。"""
        card = AttackCard.model_validate_json(str(metadata["card_payload"]))
        return RetrievedAttackCard.model_validate(
            {
                "攻击卡": card.model_dump(by_alias=True, mode="json"),
                "向量距离": float(distance),
                "元数据命中": [f"攻击类别：{filters.category}", f"日志来源：{filters.log_source}"],
            }
        )
