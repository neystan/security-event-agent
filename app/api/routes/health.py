"""容器健康检查接口。"""

from fastapi import APIRouter


router = APIRouter(tags=["健康检查"])


@router.get("/health")
def get_health() -> dict[str, str]:
    """返回后端已能接收 HTTP 请求的固定状态。"""
    return {"状态": "正常"}
