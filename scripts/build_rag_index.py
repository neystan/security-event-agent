"""离线验证来源证据并构建本地 RAG 攻击卡索引。"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.core.config import Settings
from app.rag.embedding import LocalEmbeddingModel
from app.rag.schemas import AttackCard
from app.rag.store import AttackCardStore


class RagBuildError(ValueError):
    """表示攻击卡、来源证据或资料清单不满足离线构建要求。"""


class RagStore(Protocol):
    """定义离线构建器需要的最小攻击卡存储接口。"""

    def list_card_ids(self) -> set[str]:
        """返回当前索引已经存在的卡片编号。"""

    def rebuild(self, cards: list[AttackCard]) -> int:
        """用完整攻击卡重建索引并返回实际写入数量。"""


@dataclass(frozen=True)
class RagBuildReport:
    """表示一次离线 RAG 索引构建的版本和差异结果。"""

    rag_pack_version: str
    card_count: int
    added_card_ids: list[str]
    removed_card_ids: list[str]
    source_versions: dict[str, str]
    evidence_count: int

    def to_dict(self) -> dict[str, object]:
        """将构建报告转换为可写入 JSON 的字典。"""
        return {
            "RAG包版本": self.rag_pack_version,
            "卡片数": self.card_count,
            "新增卡片编号": self.added_card_ids,
            "移除卡片编号": self.removed_card_ids,
            "来源版本": self.source_versions,
            "证据记录数": self.evidence_count,
        }


def _load_json(path: Path, description: str) -> dict[str, Any]:
    """读取并校验一个对象形态的 UTF-8 JSON 文件。"""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise RagBuildError(f"缺少{description}：{path}") from error
    except json.JSONDecodeError as error:
        raise RagBuildError(f"{description}不是有效 JSON：{path}") from error
    if not isinstance(payload, dict):
        raise RagBuildError(f"{description}必须是 JSON 对象：{path}")
    return payload


def _load_cards(cards_path: Path) -> list[AttackCard]:
    """按文件名稳定顺序读取并验证全部攻击卡。"""
    card_paths = sorted(cards_path.glob("*.json"))
    if not card_paths:
        raise RagBuildError(f"攻击卡目录为空：{cards_path}")
    cards = [AttackCard.model_validate(_load_json(path, "攻击卡")) for path in card_paths]
    card_ids = [card.card_id for card in cards]
    if len(card_ids) != len(set(card_ids)):
        raise RagBuildError("攻击卡编号不能重复。")
    return cards


def _load_manifest(cards_path: Path) -> dict[str, dict[str, Any]]:
    """读取与攻击卡同属一个 RAG 包的来源清单。"""
    manifest = _load_json(cards_path.parent / "source_manifest.json", "原始资料清单")
    raw_sources = manifest.get("sources")
    if not isinstance(raw_sources, list):
        raise RagBuildError("原始资料清单必须包含 sources 数组。")
    sources = {source.get("source_id"): source for source in raw_sources if isinstance(source, dict)}
    if not sources or None in sources or len(sources) != len(raw_sources):
        raise RagBuildError("原始资料清单含有无效或重复来源编号。")
    return sources


def _validate_card_sources(cards: list[AttackCard], cards_path: Path) -> tuple[dict[str, str], int]:
    """验证攻击卡、人工证据和原始资料清单之间的可追溯关系。"""
    manifest = _load_manifest(cards_path)
    evidence_directory = cards_path.parent / "source_evidence"
    source_versions: dict[str, str] = {}
    evidence_ids: set[str] = set()
    for card in cards:
        for source in card.sources:
            evidence = _load_json(evidence_directory / f"{source.evidence_id}.json", "来源证据")
            manifest_source = manifest.get(source.source_id)
            if manifest_source is None:
                raise RagBuildError(f"攻击卡 {card.card_id} 引用了清单外来源：{source.source_id}")
            if evidence.get("evidence_id") != source.evidence_id:
                raise RagBuildError(f"攻击卡 {card.card_id} 的证据编号不匹配：{source.evidence_id}")
            if evidence.get("source_id") != source.source_id:
                raise RagBuildError(f"证据 {source.evidence_id} 的来源编号不匹配。")
            if evidence.get("source_sha256") != source.source_sha256:
                raise RagBuildError(f"证据 {source.evidence_id} 的原始资料哈希不匹配。")
            if manifest_source.get("sha256") != source.source_sha256:
                raise RagBuildError(f"攻击卡 {card.card_id} 的来源哈希不匹配资料清单。")
            if manifest_source.get("version") != source.version:
                raise RagBuildError(f"攻击卡 {card.card_id} 的来源版本不匹配资料清单。")
            linked_card_ids = evidence.get("linked_card_ids")
            if not isinstance(linked_card_ids, list) or card.card_id not in linked_card_ids:
                raise RagBuildError(f"证据 {source.evidence_id} 未关联攻击卡 {card.card_id}。")
            source_versions[source.source_id] = source.version
            evidence_ids.add(source.evidence_id)
    return dict(sorted(source_versions.items())), len(evidence_ids)


def _default_store_factory(store_path: Path) -> AttackCardStore:
    """创建使用项目默认轻量嵌入模型的本地 Chroma 存储。"""
    settings = Settings()
    return AttackCardStore(
        store_path,
        embedding_function=LocalEmbeddingModel(settings.embedding_model_name),
        pack_version=settings.rag_pack_version,
    )


def build_rag_index(
    cards_path: Path,
    store_path: Path,
    *,
    pack_version: str = "rag-pack-v1",
    store_factory: Callable[[Path], RagStore] | None = None,
) -> RagBuildReport:
    """验证版本化攻击卡后重建本地 Chroma 索引并计算差异报告。"""
    cards = _load_cards(cards_path)
    source_versions, evidence_count = _validate_card_sources(cards, cards_path)
    store = (store_factory or _default_store_factory)(store_path)
    previous_ids = store.list_card_ids()
    current_ids = {card.card_id for card in cards}
    written_count = store.rebuild(cards)
    if written_count != len(cards):
        raise RagBuildError("攻击卡索引写入数量与已验证卡片数量不一致。")
    return RagBuildReport(
        rag_pack_version=pack_version,
        card_count=len(cards),
        added_card_ids=sorted(current_ids - previous_ids),
        removed_card_ids=sorted(previous_ids - current_ids),
        source_versions=source_versions,
        evidence_count=evidence_count,
    )


def _write_report(report_path: Path, report: RagBuildReport) -> None:
    """原子写入离线 RAG 索引构建报告。"""
    report_path.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temporary_name = tempfile.mkstemp(prefix=f".{report_path.name}.", suffix=".tmp", dir=report_path.parent)
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(file_descriptor, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(report.to_dict(), stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        temporary_path.replace(report_path)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise


def _parse_arguments() -> argparse.Namespace:
    """解析离线构建 RAG 索引所需的路径参数。"""
    settings = Settings()
    parser = argparse.ArgumentParser(description="验证攻击卡并构建本地 RAG 索引")
    parser.add_argument("--cards", type=Path, default=Path(settings.rag_cards_path), help="攻击卡目录")
    parser.add_argument("--store", type=Path, default=Path(settings.rag_store_path), help="Chroma 持久化目录")
    parser.add_argument("--report", type=Path, required=True, help="构建差异报告 JSON")
    return parser.parse_args()


def main() -> None:
    """执行一次人工触发的离线 RAG 索引构建。"""
    arguments = _parse_arguments()
    report = build_rag_index(arguments.cards, arguments.store, pack_version=Settings().rag_pack_version)
    _write_report(arguments.report, report)
    print(f"已构建 {report.card_count} 张攻击卡的本地 RAG 索引：{arguments.report}")


if __name__ == "__main__":
    main()
