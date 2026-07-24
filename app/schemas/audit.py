"""运行审计元数据契约。"""

from pydantic import BaseModel, ConfigDict, Field

from app.core.constants import AnalysisSource


class AuditMetadata(BaseModel):
    """记录一次本地工作流执行所使用的可审计元数据。"""

    model_config = ConfigDict(extra="forbid")

    app_version: str = Field(min_length=1)
    rule_version: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    model_name: str = Field(min_length=1)
    run_mode: str = Field(min_length=1)
    analysis_source: AnalysisSource = AnalysisSource.SMART_MODEL
    fallback_reason: str | None = None
