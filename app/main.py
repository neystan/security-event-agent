"""安全事件研判网页应用入口。"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.api.dependencies import build_workflow
from app.api.routes import events, health, monitoring, pages
from app.core.constants import PRESET_DEMO_EVENTS
from app.core.config import Settings, get_settings

_APP_DIRECTORY = Path(__file__).resolve().parent
_WEB_DIRECTORY = _APP_DIRECTORY / "web"


def create_app(database_path: str | Path | None = None, settings: Settings | None = None) -> FastAPI:
    """创建使用本地 SQLite 和静态中文网页的 FastAPI 应用。"""
    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        """启动时播种演示事件并重置高风险演示任务。"""
        workflow = application.state.workflow
        seeded = workflow.seed_demo_events(PRESET_DEMO_EVENTS)
        if seeded:
            logging.getLogger("uvicorn").info("种子演示事件: 创建了 %d 个新任务", seeded)
        reset_count = workflow.reset_high_risk_on_startup()
        if reset_count:
            logging.getLogger("uvicorn").info("高风险任务重置: %d 个任务回到待处理", reset_count)
        yield

    app = FastAPI(
        title="安全事件研判与响应助手", docs_url=None, redoc_url=None, lifespan=lifespan
    )
    local_settings = settings or get_settings()
    app.state.workflow = build_workflow(
        database_path or _APP_DIRECTORY.parent / "data" / "events.db", local_settings
    )
    app.state.templates = Jinja2Templates(directory=str(_WEB_DIRECTORY / "templates"))
    app.mount("/static", StaticFiles(directory=str(_WEB_DIRECTORY / "static")), name="static")
    app.include_router(health.router)
    app.include_router(pages.router)
    app.include_router(events.router)
    app.include_router(monitoring.router)
    return app


app = create_app()
