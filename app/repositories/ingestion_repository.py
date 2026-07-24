"""本地模拟日志监听数据的 SQLite 持久化。"""

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from app.core.time_utils import beijing_now, normalize_timestamp_text


class IngestionRepository:
    """只负责监听游标、原始日志和运行状态的 SQLite 读写。"""

    def __init__(self, database_path: str | Path) -> None:
        """保存数据库位置并初始化摄取相关数据表。"""
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        """建立启用外键和较长忙等的 SQLite 连接。"""
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    def _initialize(self) -> None:
        """创建监听器使用的游标、原始日志、聚合与重试表。"""
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS ingestion_checkpoints (
                    source_id TEXT PRIMARY KEY,
                    file_path TEXT NOT NULL,
                    offset INTEGER NOT NULL DEFAULT 0,
                    remainder TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS raw_logs (
                    raw_log_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_id TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    content TEXT NOT NULL,
                    fingerprint TEXT NOT NULL UNIQUE,
                    parse_status TEXT NOT NULL DEFAULT '待解析',
                    error_message TEXT,
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    normalized_log_id INTEGER,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS normalized_logs (
                    normalized_log_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    raw_log_id INTEGER NOT NULL UNIQUE REFERENCES raw_logs(raw_log_id),
                    source_id TEXT NOT NULL,
                    scenario TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    aggregation_key TEXT NOT NULL,
                    fields_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS event_aggregations (
                    aggregation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    scenario TEXT NOT NULL,
                    aggregation_key TEXT NOT NULL,
                    window_started_at TEXT NOT NULL,
                    window_ended_at TEXT NOT NULL,
                    matched_count INTEGER NOT NULL,
                    created_task_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(scenario, aggregation_key, window_started_at)
                );
                CREATE TABLE IF NOT EXISTS processing_retries (
                    retry_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    stage TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    attempt_count INTEGER NOT NULL,
                    next_attempt_at TEXT NOT NULL,
                    last_error TEXT NOT NULL,
                    resolved_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(stage, target_id)
                );
                CREATE TABLE IF NOT EXISTS listener_heartbeats (
                    heartbeat_id INTEGER PRIMARY KEY CHECK (heartbeat_id = 1),
                    last_heartbeat_at TEXT NOT NULL,
                    raw_log_count INTEGER NOT NULL DEFAULT 0,
                    parsed_count INTEGER NOT NULL DEFAULT 0,
                    failed_count INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT
                );
                """
            )
            self._normalize_existing_timestamps(connection)

    def _normalize_existing_timestamps(self, connection: sqlite3.Connection) -> None:
        """将已有监听记录及重试状态的时间统一迁移为北京时间。"""
        timestamp_columns = {
            "ingestion_checkpoints": ("updated_at",),
            "raw_logs": ("created_at", "updated_at"),
            "normalized_logs": ("occurred_at", "created_at"),
            "event_aggregations": ("window_started_at", "window_ended_at", "created_at", "updated_at"),
            "processing_retries": ("next_attempt_at", "resolved_at", "created_at", "updated_at"),
            "listener_heartbeats": ("last_heartbeat_at",),
        }
        for table_name, columns in timestamp_columns.items():
            for column_name in columns:
                rows = connection.execute(
                    f"SELECT rowid AS storage_row_id, {column_name} FROM {table_name} "
                    f"WHERE {column_name} IS NOT NULL"
                ).fetchall()
                for row in rows:
                    normalized = normalize_timestamp_text(str(row[column_name]))
                    if normalized != row[column_name]:
                        connection.execute(
                            f"UPDATE {table_name} SET {column_name} = ? WHERE rowid = ?",
                            (normalized, row["storage_row_id"]),
                        )

    def save_raw_log(self, source_id: str, file_path: str, content: str, fingerprint: str) -> dict[str, object]:
        """按内容指纹保存原始日志并返回是否首次写入。"""
        now = self._now()
        with self._connect() as connection:
            cursor = connection.execute(
                """INSERT INTO raw_logs(source_id, file_path, content, fingerprint, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(fingerprint) DO NOTHING""",
                (source_id, file_path, content, fingerprint, now, now),
            )
            row = connection.execute(
                "SELECT raw_log_id FROM raw_logs WHERE fingerprint = ?", (fingerprint,)
            ).fetchone()
        return {"已创建": cursor.rowcount == 1, "原始日志ID": row["raw_log_id"]}

    def load_checkpoint(self, source_id: str) -> dict[str, object]:
        """读取日志源的游标；首次读取时返回空游标。"""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT file_path, offset, remainder, updated_at FROM ingestion_checkpoints WHERE source_id = ?",
                (source_id,),
            ).fetchone()
        if row is None:
            return {"文件路径": None, "读取位置": 0, "未完成行": "", "更新时间": None}
        return {
            "文件路径": row["file_path"],
            "读取位置": row["offset"],
            "未完成行": row["remainder"],
            "更新时间": row["updated_at"],
        }

    def save_checkpoint(self, source_id: str, file_path: str, offset: int, remainder: str) -> None:
        """原子保存日志源的新读取位置和未完成行缓冲。"""
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO ingestion_checkpoints(source_id, file_path, offset, remainder, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET file_path = excluded.file_path,
                offset = excluded.offset, remainder = excluded.remainder, updated_at = excluded.updated_at""",
                (source_id, file_path, offset, remainder, self._now()),
            )

    def get_status_snapshot(self) -> dict[str, object]:
        """返回监听器状态页所需的本地持久化摘要。"""
        with self._connect() as connection:
            heartbeat = connection.execute("SELECT * FROM listener_heartbeats WHERE heartbeat_id = 1").fetchone()
            raw_count = connection.execute("SELECT COUNT(*) FROM raw_logs").fetchone()[0]
            parsed_count = connection.execute(
                "SELECT COUNT(*) FROM raw_logs WHERE parse_status = '已解析'"
            ).fetchone()[0]
            failed_count = connection.execute(
                "SELECT COUNT(*) FROM raw_logs WHERE parse_status = '解析失败'"
            ).fetchone()[0]
        return {
            "最近心跳": heartbeat["last_heartbeat_at"] if heartbeat else None,
            "原始日志数": raw_count,
            "解析成功数": parsed_count,
            "解析失败数": failed_count,
            "最近错误": heartbeat["last_error"] if heartbeat else None,
        }

    def list_checkpoints(self) -> list[dict[str, object]]:
        """返回各固定日志源的持久化游标，供只读监听页面展示。"""
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT source_id, file_path, offset, updated_at FROM ingestion_checkpoints
                ORDER BY source_id"""
            ).fetchall()
        return [
            {
                "日志源": row["source_id"],
                "文件路径": row["file_path"],
                "读取位置": row["offset"],
                "更新时间": row["updated_at"],
            }
            for row in rows
        ]

    def list_raw_logs(self, offset: int, limit: int) -> dict[str, object]:
        """分页返回原始日志、已解析字段、解析重试及关联任务摘要。"""
        with self._connect() as connection:
            total = int(connection.execute("SELECT COUNT(*) FROM raw_logs").fetchone()[0])
            rows = connection.execute(
                """SELECT raw.*, normalized.scenario, normalized.occurred_at, normalized.aggregation_key,
                normalized.fields_json, retry.attempt_count AS parse_retry_count,
                (SELECT aggregation.created_task_id FROM event_aggregations AS aggregation
                 WHERE aggregation.scenario = normalized.scenario
                 AND aggregation.aggregation_key = normalized.aggregation_key
                 ORDER BY aggregation.window_started_at DESC LIMIT 1) AS task_id
                FROM raw_logs AS raw
                LEFT JOIN normalized_logs AS normalized ON normalized.raw_log_id = raw.raw_log_id
                LEFT JOIN processing_retries AS retry ON retry.stage = '解析'
                AND retry.target_id = CAST(raw.raw_log_id AS TEXT) AND retry.resolved_at IS NULL
                ORDER BY raw.raw_log_id DESC LIMIT ? OFFSET ?""",
                (limit, offset),
            ).fetchall()
        return {
            "原始日志": [
                {
                    "原始日志ID": row["raw_log_id"],
                    "日志源": row["source_id"],
                    "文件路径": row["file_path"],
                    "原始内容": row["content"],
                    "解析状态": row["parse_status"],
                    "错误摘要": row["error_message"],
                    "重试次数": row["retry_count"],
                    "结构化字段": json.loads(row["fields_json"]) if row["fields_json"] else None,
                    "聚合场景": row["scenario"],
                    "关联任务ID": row["task_id"],
                    "待执行解析重试次数": row["parse_retry_count"],
                    "读取时间": row["created_at"],
                }
                for row in rows
            ],
            "分页": {"偏移量": offset, "限制": limit, "总数": total},
        }

    def count_raw_logs(self) -> int:
        """返回已持久化原始日志数量，供监听器回归测试使用。"""
        with self._connect() as connection:
            return int(connection.execute("SELECT COUNT(*) FROM raw_logs").fetchone()[0])

    def get_raw_log(self, raw_log_id: int) -> dict[str, object]:
        """读取一条原始日志及其当前解析状态。"""
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM raw_logs WHERE raw_log_id = ?", (raw_log_id,)).fetchone()
        if row is None:
            raise KeyError(f"原始日志不存在: {raw_log_id}")
        return dict(row)

    def save_normalized_log(
        self, raw_log_id: int, source_id: str, scenario: str, occurred_at: str, aggregation_key: str, fields: dict[str, object]
    ) -> int:
        """保存解析后的结构化字段并将原始日志标记为已解析。"""
        now = self._now()
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO normalized_logs(raw_log_id, source_id, scenario, occurred_at, aggregation_key, fields_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (raw_log_id, source_id, scenario, occurred_at, aggregation_key, json.dumps(fields, ensure_ascii=False), now),
            )
            normalized_id = connection.execute("SELECT last_insert_rowid()").fetchone()[0]
            connection.execute(
                """UPDATE raw_logs SET parse_status = '已解析', error_message = NULL,
                normalized_log_id = ?, updated_at = ? WHERE raw_log_id = ?""",
                (normalized_id, now, raw_log_id),
            )
        return int(normalized_id)

    def record_parse_failure(self, raw_log_id: int, error_message: str) -> None:
        """保留解析错误摘要，并为原始日志累计一次失败处理记录。"""
        with self._connect() as connection:
            connection.execute(
                """UPDATE raw_logs SET parse_status = '解析失败', error_message = ?,
                retry_count = retry_count + 1, updated_at = ? WHERE raw_log_id = ?""",
                (error_message, self._now(), raw_log_id),
            )

    def count_matching_normalized_logs(self, scenario: str, aggregation_key: str, window_started_at: str) -> int:
        """统计一个固定时间窗口内同一聚合键的结构化日志数量。"""
        with self._connect() as connection:
            return int(connection.execute(
                """SELECT COUNT(*) FROM normalized_logs WHERE scenario = ? AND aggregation_key = ? AND occurred_at >= ?""",
                (scenario, aggregation_key, window_started_at),
            ).fetchone()[0])

    def get_or_save_aggregation(
        self, scenario: str, aggregation_key: str, window_started_at: str, window_ended_at: str, matched_count: int, task_id: str | None
    ) -> str | None:
        """持久化聚合窗口，并返回该窗口已关联的任务 ID。"""
        now = self._now()
        with self._connect() as connection:
            existing = connection.execute(
                """SELECT created_task_id FROM event_aggregations
                WHERE scenario = ? AND aggregation_key = ? AND window_started_at = ?""",
                (scenario, aggregation_key, window_started_at),
            ).fetchone()
            if existing is not None:
                return existing["created_task_id"]
            connection.execute(
                """INSERT INTO event_aggregations(scenario, aggregation_key, window_started_at, window_ended_at,
                matched_count, created_task_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (scenario, aggregation_key, window_started_at, window_ended_at, matched_count, task_id, now, now),
            )
        return task_id

    def get_aggregation_task(self, scenario: str, aggregation_key: str, window_started_at: str) -> str | None:
        """读取固定聚合窗口已经创建的任务 ID。"""
        with self._connect() as connection:
            row = connection.execute(
                """SELECT created_task_id FROM event_aggregations
                WHERE scenario = ? AND aggregation_key = ? AND window_started_at = ?""",
                (scenario, aggregation_key, window_started_at),
            ).fetchone()
        return None if row is None else row["created_task_id"]

    def schedule_retry(self, stage: str, target_id: str, error_message: str, delay_seconds: int) -> dict[str, object]:
        """登记处理失败后的下一次重试，并累计该目标的失败次数。"""
        now = beijing_now()
        next_attempt_at = now + timedelta(seconds=delay_seconds)
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO processing_retries(stage, target_id, attempt_count, next_attempt_at, last_error, created_at, updated_at)
                VALUES (?, ?, 1, ?, ?, ?, ?)
                ON CONFLICT(stage, target_id) DO UPDATE SET attempt_count = processing_retries.attempt_count + 1,
                next_attempt_at = excluded.next_attempt_at, last_error = excluded.last_error,
                resolved_at = NULL, updated_at = excluded.updated_at""",
                (stage, target_id, next_attempt_at.isoformat(), error_message, now.isoformat(), now.isoformat()),
            )
        return self.get_retry(stage, target_id)

    def get_retry(self, stage: str, target_id: str) -> dict[str, object]:
        """读取指定处理阶段和目标的持久化重试记录。"""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM processing_retries WHERE stage = ? AND target_id = ?",
                (stage, target_id),
            ).fetchone()
        if row is None:
            raise KeyError(f"重试记录不存在: {stage}/{target_id}")
        return {
            "处理阶段": row["stage"],
            "目标ID": row["target_id"],
            "已尝试次数": row["attempt_count"],
            "下次重试时间": row["next_attempt_at"],
            "最后错误": row["last_error"],
        }

    def list_due_retries(self, now: datetime) -> list[dict[str, object]]:
        """返回尚未解决且到达执行时间的重试记录。"""
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT stage, target_id, attempt_count, next_attempt_at, last_error
                FROM processing_retries WHERE resolved_at IS NULL AND next_attempt_at <= ?
                ORDER BY next_attempt_at, retry_id""",
                (now.isoformat(),),
            ).fetchall()
        return [
            {
                "处理阶段": row["stage"],
                "目标ID": row["target_id"],
                "已尝试次数": row["attempt_count"],
                "下次重试时间": row["next_attempt_at"],
                "最后错误": row["last_error"],
            }
            for row in rows
        ]

    def resolve_retry(self, stage: str, target_id: str) -> None:
        """将已成功或已转人工的重试记录标记为已解决。"""
        now = self._now()
        with self._connect() as connection:
            connection.execute(
                """UPDATE processing_retries SET resolved_at = ?, updated_at = ?
                WHERE stage = ? AND target_id = ?""",
                (now, now, stage, target_id),
            )

    def clear_history(self, checkpoints: list[tuple[str, str, int]]) -> dict[str, int]:
        """清除监听历史并将每个日志源游标移动至当前文件末尾。"""
        now = self._now()
        with self._connect() as connection:
            raw_count = int(connection.execute("SELECT COUNT(*) FROM raw_logs").fetchone()[0])
            connection.execute("DELETE FROM processing_retries WHERE stage = '解析'")
            connection.execute("DELETE FROM normalized_logs")
            connection.execute("DELETE FROM raw_logs")
            connection.execute("DELETE FROM event_aggregations")
            connection.execute("DELETE FROM listener_heartbeats")
            connection.execute("DELETE FROM ingestion_checkpoints")
            connection.executemany(
                """INSERT INTO ingestion_checkpoints(source_id, file_path, offset, remainder, updated_at)
                VALUES (?, ?, ?, '', ?)""",
                [(source_id, file_path, offset, now) for source_id, file_path, offset in checkpoints],
            )
        return {"已清除原始日志数": raw_count}

    def remove_task_references(self, task_ids: list[str]) -> None:
        """删除已清除安全事件在监听聚合和模型重试中的关联引用。"""
        if not task_ids:
            return
        placeholders = ",".join("?" for _ in task_ids)
        with self._connect() as connection:
            connection.execute(
                f"DELETE FROM event_aggregations WHERE created_task_id IN ({placeholders})", task_ids
            )
            connection.execute(
                f"DELETE FROM processing_retries WHERE stage = 'LLM' AND target_id IN ({placeholders})", task_ids
            )

    def record_heartbeat(self, error_message: str | None = None) -> None:
        """更新监听器心跳、累计数量和最近错误摘要。"""
        with self._connect() as connection:
            raw_count = connection.execute("SELECT COUNT(*) FROM raw_logs").fetchone()[0]
            parsed_count = connection.execute(
                "SELECT COUNT(*) FROM raw_logs WHERE parse_status = '已解析'"
            ).fetchone()[0]
            failed_count = connection.execute(
                "SELECT COUNT(*) FROM raw_logs WHERE parse_status = '解析失败'"
            ).fetchone()[0]
            connection.execute(
                """INSERT INTO listener_heartbeats(
                heartbeat_id, last_heartbeat_at, raw_log_count, parsed_count, failed_count, last_error)
                VALUES (1, ?, ?, ?, ?, ?)
                ON CONFLICT(heartbeat_id) DO UPDATE SET last_heartbeat_at = excluded.last_heartbeat_at,
                raw_log_count = excluded.raw_log_count, parsed_count = excluded.parsed_count,
                failed_count = excluded.failed_count, last_error = excluded.last_error""",
                (self._now(), raw_count, parsed_count, failed_count, error_message),
            )

    def _now(self) -> str:
        """生成可排序且带时区的当前时间字符串。"""
        return beijing_now().isoformat()
