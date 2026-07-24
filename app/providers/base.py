"""研判提供者的最小协议。"""

from typing import Protocol

from app.schemas.analysis import AnalysisResult
from app.schemas.event import SecurityEvent


class AnalysisProvider(Protocol):
    """定义可由中心工作流调用的研判提供者。"""

    def analyze(self, event: SecurityEvent, evidence_summary: list[str]) -> tuple[AnalysisResult, bool]:
        """返回结构化研判结果及是否需要人工审批。"""
        ...
