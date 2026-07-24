"""研判结果与任务报告数据契约。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.core.constants import AnalysisSource, RiskLevel, TaskStatus


class MatchedAttackCard(BaseModel):
    """表示模型在本次研判中引用的一张已召回攻击卡。"""

    model_config = ConfigDict(validate_by_alias=True, validate_by_name=False, extra="forbid")

    card_id: str = Field(min_length=1, validation_alias="卡片编号", serialization_alias="卡片编号")
    matched_evidence: list[str] = Field(
        min_length=1, validation_alias="命中证据", serialization_alias="命中证据"
    )


class AnalysisResult(BaseModel):
    """安全事件的结构化研判结论。"""

    model_config = ConfigDict(validate_by_alias=True, validate_by_name=False, extra="forbid")

    event_id: str = Field(min_length=1, validation_alias="事件ID", serialization_alias="事件ID")
    conclusion: str = Field(min_length=1, validation_alias="研判结论", serialization_alias="研判结论")
    risk_level: RiskLevel = Field(validation_alias="风险等级", serialization_alias="风险等级")
    evidence_summary: list[str] = Field(
        min_length=1, validation_alias="证据摘要", serialization_alias="证据摘要"
    )
    recommendations: list[str] = Field(
        min_length=1, validation_alias="处置建议", serialization_alias="处置建议"
    )
    matched_attack_cards: list[MatchedAttackCard] = Field(
        default_factory=list, validation_alias="匹配攻击卡", serialization_alias="匹配攻击卡"
    )
    risk_basis: list[str] = Field(
        default_factory=list, validation_alias="风险变化依据", serialization_alias="风险变化依据"
    )
    analysis_source: AnalysisSource = Field(default=AnalysisSource.LOCAL_DEMO, exclude=True)
    analysis_fallback_reason: str | None = Field(default=None, exclude=True)


class TaskReport(BaseModel):
    """一次研判任务的状态报告。"""

    model_config = ConfigDict(validate_by_alias=True, validate_by_name=False, extra="forbid")

    task_id: str = Field(min_length=1, validation_alias="任务ID", serialization_alias="任务ID")
    event_id: str = Field(min_length=1, validation_alias="事件ID", serialization_alias="事件ID")
    status: TaskStatus = Field(validation_alias="任务状态", serialization_alias="任务状态")
    updated_at: datetime = Field(validation_alias="更新时间", serialization_alias="更新时间")
    message: str = Field(min_length=1, validation_alias="说明", serialization_alias="说明")


class TaskResponse(BaseModel):
    """任务提交后的统一响应结构。"""

    model_config = ConfigDict(validate_by_alias=True, validate_by_name=False, extra="forbid")

    report: TaskReport = Field(validation_alias="任务报告", serialization_alias="任务报告")
    analysis: AnalysisResult | None = Field(
        default=None, validation_alias="研判结果", serialization_alias="研判结果"
    )
