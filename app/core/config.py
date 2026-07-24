"""应用环境配置。"""

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.constants import RunMode
from app.schemas.audit import AuditMetadata


class Settings(BaseSettings):
    """从环境变量加载应用配置。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="SECURITY_AGENT_",
        extra="ignore",
    )

    run_mode: RunMode = RunMode.DEVELOPMENT
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    app_version: str = "app-v1"
    rule_version: str = "rule-v1"
    prompt_version: str = "prompt-v1"
    llm_model: str = "未配置模型"
    fallback_reason: str | None = "未触发回退"
    rag_cards_path: str = "rag/cards"
    rag_store_path: str = "runtime/rag/chroma"
    embedding_model_name: str = "BAAI/bge-small-zh-v1.5"
    rag_pack_version: str = "rag-pack-v1"

    def to_audit_metadata(self) -> AuditMetadata:
        """将当前配置转换为需要持久化的审计元数据。"""
        return AuditMetadata(
            app_version=self.app_version,
            rule_version=self.rule_version,
            prompt_version=self.prompt_version,
            model_name=self.llm_model,
            run_mode=self.run_mode.value,
            fallback_reason=self.fallback_reason,
        )


def get_settings() -> Settings:
    """创建当前进程使用的配置实例。"""
    return Settings()
