"""安全事件输入数据契约。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.constants import RiskLevel
from app.core.time_utils import to_beijing_time
from app.rag.schemas import RagRetrievalFacts


class SecurityEvent(BaseModel):
    """需要研判的安全事件。"""

    model_config = ConfigDict(validate_by_alias=True, validate_by_name=False, extra="forbid")

    event_id: str = Field(min_length=1, validation_alias="事件ID", serialization_alias="事件ID")
    event_type: str = Field(min_length=1, validation_alias="事件类型", serialization_alias="事件类型")
    description: str = Field(min_length=1, validation_alias="事件描述", serialization_alias="事件描述")
    risk_level: RiskLevel = Field(validation_alias="风险等级", serialization_alias="风险等级")
    evidence: list[str] = Field(min_length=1, validation_alias="证据", serialization_alias="证据")
    occurred_at: datetime = Field(validation_alias="发生时间", serialization_alias="发生时间")
    source: str = Field(min_length=1, validation_alias="来源", serialization_alias="来源")
    rag_facts: RagRetrievalFacts | None = Field(
        default=None, validation_alias="RAG检索事实", serialization_alias="RAG检索事实"
    )

    @field_validator("occurred_at")
    @classmethod
    def normalize_occurred_at_to_beijing_time(cls, value: datetime) -> datetime:
        """将输入事件发生时间统一规范为北京时间。"""
        return to_beijing_time(value)
