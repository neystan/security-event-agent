"""本地模拟日志的独立轮询监听入口。"""

import hashlib
import time
from pathlib import Path

from app.api.dependencies import build_workflow
from app.ingestion.config import DEFAULT_DATABASE_PATH, LOG_SOURCES, POLLING_INTERVAL_SECONDS, RUNTIME_LOG_DIRECTORY
from app.ingestion.models import LogSource
from app.repositories.ingestion_repository import IngestionRepository
from app.ingestion.service import IngestionService
from app.workflow import SecurityEventWorkflow


class PollingListener:
    """按固定间隔读取本地模拟日志并保存新增原始行。"""

    def __init__(
        self,
        database_path: str | Path,
        sources: tuple[LogSource, ...] = LOG_SOURCES,
        log_directory: Path = RUNTIME_LOG_DIRECTORY,
        workflow: SecurityEventWorkflow | None = None,
    ) -> None:
        """装配固定日志源、运行目录和对应摄取仓储。"""
        self.repository = IngestionRepository(database_path)
        self.workflow = workflow or build_workflow(database_path)
        self.service = IngestionService(self.repository, self.workflow)
        self.sources = sources
        self.log_directory = log_directory

    def run_once(self) -> None:
        """读取所有日志源本轮新增完整行并更新监听心跳。"""
        latest_error = None
        for source in self.sources:
            try:
                self._read_source(source)
            except OSError as error:
                latest_error = f"{source.display_name}：{error}"
        self.service.process_due_retries()
        self.repository.record_heartbeat(latest_error)

    def run_forever(self) -> None:
        """持续轮询，直到用户在独立终端按 Ctrl+C 停止。"""
        while True:
            self.run_once()
            time.sleep(POLLING_INTERVAL_SECONDS)

    def _read_source(self, source: LogSource) -> None:
        """读取单个文件末尾新增字节，并只确认已结束的完整文本行。"""
        path = self.log_directory / source.file_name
        if not path.exists():
            return
        checkpoint = self.repository.load_checkpoint(source.source_id)
        offset = int(checkpoint["读取位置"])
        remainder = str(checkpoint["未完成行"])
        content = path.read_bytes()
        if len(content) < offset:
            offset = 0
            remainder = ""
        appended = content[offset:].decode("utf-8", errors="replace")
        complete_text, next_remainder = self._split_complete_lines(remainder + appended)
        for line in complete_text:
            fingerprint = hashlib.sha256(
                f"{source.source_id}|{path.resolve()}|{line}".encode("utf-8")
            ).hexdigest()
            raw_log = self.repository.save_raw_log(source.source_id, str(path), line, fingerprint)
            if raw_log["已创建"]:
                self.service.process_raw_log(int(raw_log["原始日志ID"]))
        self.repository.save_checkpoint(source.source_id, str(path), len(content), next_remainder)

    def _split_complete_lines(self, content: str) -> tuple[list[str], str]:
        """分离以换行结束的完整日志行，并保留最后未完成的片段。"""
        last_newline = content.rfind("\n")
        if last_newline < 0:
            return [], content
        complete = [line for line in content[:last_newline].splitlines() if line]
        return complete, content[last_newline + 1 :]


def main() -> None:
    """以项目默认数据库和日志目录启动独立监听器。"""
    listener = PollingListener(DEFAULT_DATABASE_PATH)
    listener.run_forever()


if __name__ == "__main__":
    main()
