"""FastAPI 的应用装配与工作流依赖。"""

from pathlib import Path

from fastapi import Request

from app.core.config import Settings, get_settings
from app.rag.embedding import LocalEmbeddingModel
from app.rag.retriever import AttackCardRetriever
from app.rag.store import AttackCardStore
from app.workflow import SecurityEventWorkflow


def build_workflow(
    database_path: str | Path, settings: Settings | None = None
) -> SecurityEventWorkflow:
    """装配配置、仓储和研判提供者共用的唯一工作流实例。"""
    resolved_settings = settings or get_settings()
    embedding_model = LocalEmbeddingModel(resolved_settings.embedding_model_name)
    rag_store = AttackCardStore(
        Path(resolved_settings.rag_store_path),
        embedding_model,
        resolved_settings.rag_pack_version,
    )
    rag_retriever = AttackCardRetriever(rag_store, embedding_model)
    return SecurityEventWorkflow(database_path, resolved_settings, rag_retriever=rag_retriever)


def get_workflow(request: Request) -> SecurityEventWorkflow:
    """从应用状态中取得唯一的安全事件工作流。"""
    return request.app.state.workflow
