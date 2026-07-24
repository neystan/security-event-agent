"""本地协作闭环的请求数据契约。"""

from pydantic import BaseModel, ConfigDict, Field

from app.core.constants import ApprovalAction


class AssignmentRequest(BaseModel):
    """本地演示中的负责人改派请求。"""

    model_config = ConfigDict(validate_by_alias=True, validate_by_name=False, extra="forbid")

    current_operator: str = Field(min_length=1, validation_alias="当前操作人", serialization_alias="当前操作人")
    assignee: str = Field(min_length=1, validation_alias="负责人", serialization_alias="负责人")


class NoteRequest(BaseModel):
    """本地演示中的追加跟进备注请求。"""

    model_config = ConfigDict(validate_by_alias=True, validate_by_name=False, extra="forbid")

    current_operator: str = Field(min_length=1, validation_alias="当前操作人", serialization_alias="当前操作人")
    content: str = Field(min_length=1, validation_alias="备注内容", serialization_alias="备注内容")


class RetryAnalysisRequest(BaseModel):
    """负责人或系统管理员重新触发智能研判的本地请求。"""

    model_config = ConfigDict(validate_by_alias=True, validate_by_name=False, extra="forbid")

    current_operator: str = Field(min_length=1, validation_alias="当前操作人", serialization_alias="当前操作人")


class DispositionResultRequest(BaseModel):
    """系统管理员覆盖当前处置方式的本地请求。"""

    model_config = ConfigDict(validate_by_alias=True, validate_by_name=False, extra="forbid")

    current_operator: str = Field(min_length=1, validation_alias="当前操作人", serialization_alias="当前操作人")
    action: ApprovalAction = Field(validation_alias="处置操作", serialization_alias="处置操作")
