"""本地监听状态和原始日志的只读接口。"""

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_workflow
from app.workflow import SecurityEventWorkflow

router = APIRouter(prefix="/api/monitoring", tags=["本地监听"])


@router.get("/status")
def get_monitoring_status(workflow: SecurityEventWorkflow = Depends(get_workflow)) -> dict[str, object]:
    """返回本地监听器心跳、计数和固定日志源游标。"""
    return workflow.get_monitoring_status()


@router.get("/raw-logs")
def list_raw_logs(
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    workflow: SecurityEventWorkflow = Depends(get_workflow),
) -> dict[str, object]:
    """分页读取已保存的本地原始日志及其处理状态。"""
    return workflow.list_monitoring_raw_logs(offset, limit)


@router.delete("/history")
def clear_monitoring_history(workflow: SecurityEventWorkflow = Depends(get_workflow)) -> dict[str, int]:
    """清除监听历史并保留已创建的安全事件。"""
    return workflow.clear_monitoring_history()
