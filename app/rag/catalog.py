"""为详情和报告提供只读的本地攻击卡查询。"""

from pathlib import Path

from app.rag.schemas import AttackCard


class AttackCardCatalog:
    """按稳定卡片编号读取版本化攻击卡，不访问向量库或网络。"""

    def __init__(self, cards_path: Path) -> None:
        """保存攻击卡目录，实际读取延迟到按编号查询时执行。"""
        self.cards_path = cards_path

    def get(self, card_id: str) -> AttackCard | None:
        """返回指定攻击卡；本地文件不存在时返回空结果。"""
        card_path = self.cards_path / f"{card_id}.json"
        if not card_path.is_file():
            return None
        return AttackCard.model_validate_json(card_path.read_text(encoding="utf-8"))
