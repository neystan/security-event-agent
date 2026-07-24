"""中文网页路由。"""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

router = APIRouter()


@router.get("/", response_class=HTMLResponse, include_in_schema=False)
def home_page(request: Request) -> HTMLResponse:
    """返回本地安全事件研判首页。"""
    return request.app.state.templates.TemplateResponse(request, "index.html")


@router.get("/monitoring", response_class=HTMLResponse, include_in_schema=False)
def monitoring_page(request: Request) -> HTMLResponse:
    """返回本地监听状态和原始日志的独立只读页面。"""
    return request.app.state.templates.TemplateResponse(request, "monitoring.html")
