"""RAG 攻击卡及其来源的结构化数据契约。"""

from pydantic import BaseModel, ConfigDict, Field

from app.core.constants import RiskLevel


class RagRetrievalFacts(BaseModel):
    """表示监听器保存的、可安全用于 RAG 的结构化事件事实。"""

    model_config = ConfigDict(validate_by_alias=True, validate_by_name=False, extra="forbid")

    log_source: str = Field(min_length=1, validation_alias="日志来源", serialization_alias="日志来源")
    fields: dict[str, object] = Field(min_length=1, validation_alias="字段", serialization_alias="字段")
    aggregation: dict[str, object] = Field(
        min_length=1, validation_alias="聚合指标", serialization_alias="聚合指标"
    )
    attack_category: str | None = Field(
        default=None, validation_alias="攻击类别", serialization_alias="攻击类别"
    )


class RagSource(BaseModel):
    """表示攻击卡引用的一条人工审核来源证据。"""

    model_config = ConfigDict(validate_by_alias=True, validate_by_name=False, extra="forbid")

    evidence_id: str = Field(min_length=1, validation_alias="证据记录", serialization_alias="证据记录")
    source_id: str = Field(min_length=1, validation_alias="来源编号", serialization_alias="来源编号")
    organization: str = Field(min_length=1, validation_alias="来源机构", serialization_alias="来源机构")
    version: str = Field(min_length=1, validation_alias="文档版本", serialization_alias="文档版本")
    source_sha256: str = Field(
        min_length=64,
        max_length=64,
        validation_alias="原始资料SHA-256",
        serialization_alias="原始资料SHA-256",
    )
    url: str = Field(min_length=1, validation_alias="固定URL", serialization_alias="固定URL")
    locator: str = Field(min_length=1, validation_alias="定位说明", serialization_alias="定位说明")


class AttackCard(BaseModel):
    """表示一张不可拆分、可追溯且可检索的攻击卡。"""

    model_config = ConfigDict(validate_by_alias=True, validate_by_name=False, extra="forbid")

    card_id: str = Field(min_length=1, validation_alias="卡片编号", serialization_alias="卡片编号")
    attack_name: str = Field(min_length=1, validation_alias="攻击名称", serialization_alias="攻击名称")
    attack_category: str = Field(min_length=1, validation_alias="攻击类别", serialization_alias="攻击类别")
    applicable_log_sources: list[str] = Field(
        min_length=1, max_length=1, validation_alias="适用日志来源", serialization_alias="适用日志来源"
    )
    event_types: list[str] = Field(min_length=1, validation_alias="关联事件类型", serialization_alias="关联事件类型")
    required_fact_fields: list[str] = Field(
        min_length=1, validation_alias="必要事实字段", serialization_alias="必要事实字段"
    )
    attack_techniques: list[str] = Field(
        min_length=1, validation_alias="攻击技术", serialization_alias="攻击技术"
    )
    overview: str = Field(min_length=1, validation_alias="攻击概述", serialization_alias="攻击概述")
    impact: str = Field(min_length=1, validation_alias="可能影响", serialization_alias="可能影响")
    baseline_risk_level: RiskLevel = Field(
        validation_alias="基准风险等级", serialization_alias="基准风险等级"
    )
    risk_escalation_conditions: list[str] = Field(
        min_length=1, validation_alias="风险升级条件", serialization_alias="风险升级条件"
    )
    risk_deescalation_conditions: list[str] = Field(
        min_length=1, validation_alias="风险降级条件", serialization_alias="风险降级条件"
    )
    no_auto_close_conditions: list[str] = Field(
        min_length=1, validation_alias="禁止自动关闭条件", serialization_alias="禁止自动关闭条件"
    )
    response_recommendations: list[str] = Field(
        min_length=1, validation_alias="建议处置", serialization_alias="建议处置"
    )
    sources: list[RagSource] = Field(min_length=1, validation_alias="官方来源", serialization_alias="官方来源")

    def retrieval_text(self) -> str:
        """把整张攻击卡转换为一个稳定且不可拆分的中文检索文本。"""
        source_text = "；".join(
            f"{source.organization} {source.version}（{source.evidence_id}，{source.url}，{source.locator}）"
            for source in self.sources
        )
        return "\n".join(
            [
                f"卡片编号：{self.card_id}",
                f"攻击名称：{self.attack_name}",
                f"攻击类别：{self.attack_category}",
                f"适用日志来源：{'；'.join(self.applicable_log_sources)}",
                f"关联事件类型：{'；'.join(self.event_types)}",
                f"必要事实字段：{'；'.join(self.required_fact_fields)}",
                f"攻击技术：{'；'.join(self.attack_techniques)}",
                f"攻击概述：{self.overview}",
                f"可能影响：{self.impact}",
                f"基准风险等级：{self.baseline_risk_level.value}",
                f"风险升级条件：{'；'.join(self.risk_escalation_conditions)}",
                f"风险降级条件：{'；'.join(self.risk_deescalation_conditions)}",
                f"禁止自动关闭条件：{'；'.join(self.no_auto_close_conditions)}",
                f"建议处置：{'；'.join(self.response_recommendations)}",
                f"官方来源：{source_text}",
            ]
        )

    def log_source_matches(self, log_source: str) -> bool:
        """判断攻击卡是否适用于指定的单一原生日志来源。"""
        return log_source in self.applicable_log_sources


class RetrievedAttackCard(BaseModel):
    """表示一次 RAG 检索返回的完整攻击卡及其距离。"""

    model_config = ConfigDict(validate_by_alias=True, validate_by_name=False, extra="forbid")

    card: AttackCard = Field(validation_alias="攻击卡", serialization_alias="攻击卡")
    distance: float = Field(ge=0, validation_alias="向量距离", serialization_alias="向量距离")
    metadata_matches: list[str] = Field(
        default_factory=list, validation_alias="元数据命中", serialization_alias="元数据命中"
    )
