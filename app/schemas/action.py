"""审批操作数据契约。"""

from pydantic import BaseModel, ConfigDict, Field

from app.core.constants import ApprovalAction


class ApprovalRequest(BaseModel):
    """人工对研判建议作出的审批请求。"""

    model_config = ConfigDict(validate_by_alias=True, validate_by_name=False, extra="forbid")

    event_id: str = Field(min_length=1, validation_alias="事件ID", serialization_alias="事件ID")
    action: ApprovalAction = Field(validation_alias="审批操作", serialization_alias="审批操作")
    approver: str = Field(min_length=1, validation_alias="审批人", serialization_alias="审批人")
    comment: str | None = Field(default=None, validation_alias="审批意见", serialization_alias="审批意见")
