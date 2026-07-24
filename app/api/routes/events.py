"""安全事件本地 JSON 接口。"""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.dependencies import get_workflow
from app.core.exceptions import ApprovalError, DuplicateEventError, EmptySummaryReportError
from app.providers.openai_compatible import CompatibleModelUnavailable
from app.schemas.action import ApprovalRequest
from app.schemas.collaboration import AssignmentRequest, DispositionResultRequest, NoteRequest, RetryAnalysisRequest
from app.schemas.event import SecurityEvent
from app.workflow import SecurityEventWorkflow

router = APIRouter(prefix="/api/events", tags=["安全事件"])

@router.get("")
def list_events(
    tab: str = "待处理",
    scope: Literal["all", "mine"] = "all",
    operator: str | None = None,
    workflow: SecurityEventWorkflow = Depends(get_workflow),
) -> list[dict[str, object]]:
    """返回指定标签页的当前任务列表。"""
    return workflow.list_tasks(tab, scope, operator)
@router.post("", status_code=status.HTTP_201_CREATED)
def create_event(
    event: SecurityEvent,
    analysis_mode: Literal["演示模式", "智能模式"] = "智能模式",
    workflow: SecurityEventWorkflow = Depends(get_workflow),
) -> dict[str, object]:
    """接收中文事件 JSON，创建并完成本地研判任务。"""
    try:
        analyzed = workflow.create_and_analyze(event, analysis_mode)
    except DuplicateEventError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"错误码": "事件ID冲突", "消息": str(error)},
        ) from error
    except (ApprovalError, ValueError) as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    return analyzed.model_dump(by_alias=True, mode="json")


@router.get("/summary-report")
def get_status_summary_report(
    tab: str = "待处理",
    workflow: SecurityEventWorkflow = Depends(get_workflow),
) -> dict[str, object]:
    """返回指定状态的本地批量报告预览与 Markdown 文本。"""
    try:
        return workflow.generate_status_summary_report(tab)
    except EmptySummaryReportError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)) from error


@router.delete("/history")
def clear_event_history(workflow: SecurityEventWorkflow = Depends(get_workflow)) -> dict[str, int]:
    """清除非原始演示事件并保留固定三条演示事件。"""
    return workflow.clear_event_history()


@router.get("/{task_id}")
def get_event_task(task_id: str, workflow: SecurityEventWorkflow = Depends(get_workflow)) -> dict[str, object]:
    """读取指定任务的事件、研判、审批和审计信息。"""
    try:
        return workflow.get_task_detail_payload(task_id)
    except KeyError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="任务不存在") from error


@router.post("/{task_id}/approval")
def approve_event_task(
    task_id: str,
    approval: ApprovalRequest,
    workflow: SecurityEventWorkflow = Depends(get_workflow),
) -> dict[str, object]:
    """记录批准模拟处置或人工复核的本地审批操作。"""
    try:
        result = workflow.record_approval(task_id, approval)
    except KeyError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="任务不存在") from error
    except ApprovalError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    return result.model_dump(by_alias=True, mode="json")


@router.post("/{task_id}/assignment")
def assign_event_task(
    task_id: str,
    request: AssignmentRequest,
    workflow: SecurityEventWorkflow = Depends(get_workflow),
) -> dict[str, object]:
    """由当前负责人或系统管理员改派待处理事件。"""
    try:
        return workflow.assign_task(task_id, request)
    except KeyError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="任务不存在") from error
    except ApprovalError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@router.post("/{task_id}/notes")
def add_event_note(
    task_id: str,
    request: NoteRequest,
    workflow: SecurityEventWorkflow = Depends(get_workflow),
) -> dict[str, object]:
    """允许任何本地操作人为事件追加跟进备注。"""
    try:
        return workflow.add_note(task_id, request)
    except KeyError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="任务不存在") from error
    except ApprovalError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@router.post("/{task_id}/retry-analysis")
def retry_event_analysis(
    task_id: str,
    request: RetryAnalysisRequest,
    workflow: SecurityEventWorkflow = Depends(get_workflow),
) -> dict[str, object]:
    """仅允许负责人或系统管理员重新发起一次兼容模型智能研判。"""
    try:
        result = workflow.retry_failed_analysis(task_id, request.current_operator)
    except KeyError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="任务不存在") from error
    except (ApprovalError, CompatibleModelUnavailable) as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    return result.model_dump(by_alias=True, mode="json")


@router.put("/{task_id}/disposition-result")
def update_event_disposition_result(
    task_id: str,
    request: DispositionResultRequest,
    workflow: SecurityEventWorkflow = Depends(get_workflow),
) -> dict[str, object]:
    """仅由系统管理员覆盖已处置事件的当前处置方式。"""
    try:
        return workflow.update_disposition_result(task_id, request)
    except KeyError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="任务不存在") from error
    except ApprovalError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@router.get("/{task_id}/report")
def get_event_report(task_id: str, workflow: SecurityEventWorkflow = Depends(get_workflow)) -> dict[str, object]:
    """返回由工作流生成并持久化的中文报告及其真实审计信息。"""
    try:
        report = workflow.generate_report(task_id)
        return {"报告": report, "审计信息": workflow.get_task_detail_payload(task_id)["审计信息"]}
    except KeyError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="任务不存在") from error
