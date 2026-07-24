"""安全事件及其关联记录的 SQLite 持久化。"""

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from app.core.constants import CollaborationAction, DEFAULT_ASSIGNEE, RiskLevel, TaskStatus
from app.core.exceptions import DuplicateEventError
from app.core.time_utils import beijing_now, normalize_timestamp_text
from app.schemas.action import ApprovalRequest
from app.schemas.analysis import AnalysisResult
from app.schemas.audit import AuditMetadata
from app.schemas.event import SecurityEvent


def _extract_event_field(event_raw,field):
    return json.loads(event_raw).get(field, "")


_TASK4_AUDIT_COLUMNS = {
    "tasks": {"analysis_source": "TEXT NOT NULL DEFAULT 'local_demo'"},
    "analyses": {"analysis_source": "TEXT NOT NULL DEFAULT 'local_demo'"},
    "approvals": {"analysis_source": "TEXT NOT NULL DEFAULT 'local_demo'"},
    "reports": {"analysis_source": "TEXT NOT NULL DEFAULT 'local_demo'"},
}

_COLLABORATION_TASK_COLUMNS = {
    "current_assignee": f"TEXT NOT NULL DEFAULT '{DEFAULT_ASSIGNEE}'",
    "disposition_result": "TEXT",
    "disposition_operator": "TEXT",
}

_INGESTION_TASK_COLUMNS = {
    "analysis_failure_reason": "TEXT",
}


def _serialize(model: object) -> str:
    """将 Pydantic 数据契约转换为可保存的 JSON 文本。"""
    return json.dumps(model.model_dump(by_alias=True, mode="json"), ensure_ascii=False)


def _deserialize_event(raw: str) -> SecurityEvent:
    """将事件 JSON 文本恢复为数据契约。"""
    return SecurityEvent.model_validate(json.loads(raw))


def _deserialize_analysis(raw: str) -> AnalysisResult:
    """将研判 JSON 文本恢复为数据契约。"""
    return AnalysisResult.model_validate(json.loads(raw))


def _deserialize_approval(raw: str) -> ApprovalRequest:
    """将审批 JSON 文本恢复为数据契约。"""
    return ApprovalRequest.model_validate(json.loads(raw))


class EventRepository:
    """只负责安全事件相关数据的 SQLite 读写。"""

    def __init__(self, database_path: str | Path) -> None:
        """初始化数据库路径并创建所需数据表。"""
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
        """创建任务、研判、审批和报告数据表。"""
        with self._connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    event_id TEXT NOT NULL UNIQUE,
                    event_raw TEXT NOT NULL,
                    event_version TEXT NOT NULL,
                    status TEXT NOT NULL,
                    app_version TEXT NOT NULL,
                    rule_version TEXT NOT NULL,
                    prompt_version TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    run_mode TEXT NOT NULL,
                    analysis_source TEXT NOT NULL,
                    fallback_reason TEXT,
                    current_assignee TEXT NOT NULL DEFAULT '值班分析员',
                    disposition_result TEXT,
                    disposition_operator TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS analyses (
                    task_id TEXT PRIMARY KEY REFERENCES tasks(task_id),
                    analysis_raw TEXT NOT NULL,
                    analysis_version TEXT NOT NULL,
                    app_version TEXT NOT NULL,
                    rule_version TEXT NOT NULL,
                    prompt_version TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    run_mode TEXT NOT NULL,
                    analysis_source TEXT NOT NULL,
                    fallback_reason TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS approvals (
                    approval_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL REFERENCES tasks(task_id),
                    approval_raw TEXT NOT NULL,
                    approval_version TEXT NOT NULL,
                    app_version TEXT NOT NULL,
                    rule_version TEXT NOT NULL,
                    prompt_version TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    run_mode TEXT NOT NULL,
                    analysis_source TEXT NOT NULL,
                    fallback_reason TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS reports (
                    task_id TEXT PRIMARY KEY REFERENCES tasks(task_id),
                    content TEXT NOT NULL,
                    report_version TEXT NOT NULL,
                    app_version TEXT NOT NULL,
                    rule_version TEXT NOT NULL,
                    prompt_version TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    run_mode TEXT NOT NULL,
                    analysis_source TEXT NOT NULL,
                    fallback_reason TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS collaboration_records (
                    record_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL REFERENCES tasks(task_id),
                    action_type TEXT NOT NULL,
                    operator TEXT NOT NULL,
                    previous_assignee TEXT,
                    current_assignee TEXT,
                    content TEXT,
                    created_at TEXT NOT NULL
                );
                """
            )
            self._migrate_task4_audit_columns(connection)
            self._migrate_collaboration_task_columns(connection)
            self._migrate_ingestion_task_columns(connection)
            self._normalize_existing_timestamps(connection)

    def _migrate_task4_audit_columns(self, connection: sqlite3.Connection) -> None:
        """为任务 4 前的 SQLite 文件补齐审计来源列，保留既有记录。"""
        for table_name, required_columns in _TASK4_AUDIT_COLUMNS.items():
            existing_columns = {
                row["name"] for row in connection.execute(f"PRAGMA table_info({table_name})")
            }
            for column_name, column_definition in required_columns.items():
                if column_name not in existing_columns:
                    connection.execute(
                        f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_definition}"
                    )

    def _migrate_collaboration_task_columns(self, connection: sqlite3.Connection) -> None:
        """为已有 SQLite 任务补齐协作负责人和处置结果列。"""
        existing_columns = {row["name"] for row in connection.execute("PRAGMA table_info(tasks)")}
        for column_name, column_definition in _COLLABORATION_TASK_COLUMNS.items():
            if column_name not in existing_columns:
                connection.execute(f"ALTER TABLE tasks ADD COLUMN {column_name} {column_definition}")

    def _migrate_ingestion_task_columns(self, connection: sqlite3.Connection) -> None:
        """为已有任务补齐自动研判失败原因列。"""
        existing_columns = {row["name"] for row in connection.execute("PRAGMA table_info(tasks)")}
        for column_name, column_definition in _INGESTION_TASK_COLUMNS.items():
            if column_name not in existing_columns:
                connection.execute(f"ALTER TABLE tasks ADD COLUMN {column_name} {column_definition}")

    def _normalize_existing_timestamps(self, connection: sqlite3.Connection) -> None:
        """将已有事件任务及其审计记录的时间统一迁移为北京时间。"""
        timestamp_columns = {
            "tasks": ("created_at", "updated_at"),
            "analyses": ("created_at",),
            "approvals": ("created_at",),
            "reports": ("created_at",),
            "collaboration_records": ("created_at",),
        }
        for table_name, columns in timestamp_columns.items():
            for column_name in columns:
                rows = connection.execute(
                    f"SELECT rowid AS storage_row_id, {column_name} FROM {table_name}"
                ).fetchall()
                for row in rows:
                    normalized = normalize_timestamp_text(str(row[column_name]))
                    if normalized != row[column_name]:
                        connection.execute(
                            f"UPDATE {table_name} SET {column_name} = ? WHERE rowid = ?",
                            (normalized, row["storage_row_id"]),
                        )

    def _audit_values(self, audit: AuditMetadata) -> tuple[str, str, str, str, str, str, str | None]:
        """按各表统一的列顺序整理审计元数据。"""
        return (
            audit.app_version,
            audit.rule_version,
            audit.prompt_version,
            audit.model_name,
            audit.run_mode,
            audit.analysis_source.value,
            audit.fallback_reason,
        )

    def _audit_from_row(self, row: sqlite3.Row) -> dict:
        """从 SQLite 记录恢复审计元数据字典。"""
        return {
            "app_version": row["app_version"],
            "rule_version": row["rule_version"],
            "prompt_version": row["prompt_version"],
            "model_name": row["model_name"],
            "run_mode": row["run_mode"],
            "analysis_source": row["analysis_source"],
            "fallback_reason": row["fallback_reason"],
        }

    def create_event(self, event: SecurityEvent, audit: AuditMetadata, event_version: str = "event-v1") -> dict:

        """创建待处理任务并保存事件原文。"""
        task_id = str(uuid4())
        now = beijing_now().isoformat()
        try:
            with self._connect() as connection:
                connection.execute(
                    """INSERT INTO tasks(task_id, event_id, event_raw, event_version, status,
                    app_version, rule_version, prompt_version, model_name, run_mode, analysis_source, fallback_reason,
                    created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        task_id, event.event_id, _serialize(event), event_version, TaskStatus.PENDING.value,
                        *self._audit_values(audit), now, now,
                    ),
                )
        except sqlite3.IntegrityError as error:
            if "tasks.event_id" not in str(error):
                raise
            raise DuplicateEventError(event.event_id) from error
        return {
            "task_id": task_id,
            "event_id": event.event_id,
            "status": TaskStatus.PENDING,
            "updated_at": now,
            "current_assignee": DEFAULT_ASSIGNEE,
            "disposition_result": None,
            "disposition_operator": None,
            "analysis_failure_reason": None,
            "audit": audit.model_dump(),
        }

    def list_by_status(self, statuses, current_assignee: str | None = None):
        """按状态读取任务摘要，并可按当前负责人筛选。"""
        sv = [s.value for s in statuses]
        with self._connect() as conn:
            ph = ",".join("?" * len(sv))
            sql = "SELECT task_id, event_id, event_raw, status, current_assignee, updated_at FROM tasks WHERE status IN (" + ph + ")"
            parameters = sv
            if current_assignee is not None:
                sql += " AND current_assignee = ?"
                parameters = [*sv, current_assignee]
            rows = conn.execute(sql + " ORDER BY updated_at DESC", parameters).fetchall()
            return [{
                chr(20219)+chr(21153)+"ID": r["task_id"],
                chr(20107)+chr(20214)+"ID": r["event_id"],
                chr(20107)+chr(20214)+chr(31867)+chr(22411): _extract_event_field(r["event_raw"], chr(20107)+chr(20214)+chr(31867)+chr(22411)),
                chr(20107)+chr(20214)+chr(25551)+chr(36848): _extract_event_field(r["event_raw"], chr(20107)+chr(20214)+chr(25551)+chr(36848)),
                chr(20219)+chr(21153)+chr(29366)+chr(24577): r["status"],
                "当前负责人": r["current_assignee"],
                chr(26356)+chr(26032)+chr(26102)+chr(38388): r["updated_at"],
            } for r in rows]

    def list_task_details_by_status(self, statuses: tuple[TaskStatus, ...]) -> list[dict]:
        """按任务更新时间倒序读取指定状态的完整任务详情。"""
        placeholders = ",".join("?" for _ in statuses)
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT task_id FROM tasks WHERE status IN ({placeholders}) ORDER BY updated_at DESC",
                [status.value for status in statuses],
            ).fetchall()
        return [self.get_task_details(row["task_id"]) for row in rows]

    def seed_demo_events(self, events, event_version, audit):
        count = 0
        now = beijing_now().isoformat()
        with self._connect() as conn:
            for ed in events:
                event = SecurityEvent.model_validate(ed)
                if conn.execute("SELECT 1 FROM tasks WHERE event_id = ?", (event.event_id,)).fetchone():
                    continue
                tid = str(uuid4())
                conn.execute(
                    "INSERT INTO tasks(task_id, event_id, event_raw, event_version, status, app_version, rule_version, prompt_version, model_name, run_mode, analysis_source, fallback_reason, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (tid, event.event_id, _serialize(event), event_version, TaskStatus.PENDING.value, *self._audit_values(audit), now, now))
                count += 1
        return count

    def reset_high_risk_terminal_events(self):
        ts = (TaskStatus.COMPLETED.value, TaskStatus.SIMULATED_REMEDIATION.value, TaskStatus.HUMAN_REVIEW.value)
        hr = (RiskLevel.HIGH.value, RiskLevel.CRITICAL.value)
        now = beijing_now().isoformat()
        with self._connect() as conn:
            s1 = ",".join("?" * len(ts))
            s2 = ",".join("?" * len(hr))
            risk_field = chr(39118)+chr(38505)+chr(31561)+chr(32423)
            sql = "SELECT t.task_id FROM tasks t JOIN analyses a ON t.task_id = a.task_id WHERE t.event_id LIKE 'demo-%' AND t.status IN (" + s1 + ") AND json_extract(a.analysis_raw, " + chr(39) + chr(36) + chr(46) + risk_field + chr(39) + ") IN (" + s2 + ")"
            rows = conn.execute(sql, [*ts, *hr]).fetchall()
            count = 0
            for row in rows:
                conn.execute("UPDATE tasks SET status = ?, updated_at = ? WHERE task_id = ?", (TaskStatus.AWAITING_APPROVAL.value, now, row["task_id"]))
                count += 1
            return count

    def delete_all_events(self):
        with self._connect() as conn:
            c = conn.execute("SELECT COUNT(*) FROM approvals")
            a_cnt = c.fetchone()[0]
            c = conn.execute("SELECT COUNT(*) FROM reports")
            r_cnt = c.fetchone()[0]
            c = conn.execute("SELECT COUNT(*) FROM analyses")
            an_cnt = c.fetchone()[0]
            c = conn.execute("SELECT COUNT(*) FROM tasks")
            t_cnt = c.fetchone()[0]
            conn.execute("DELETE FROM collaboration_records")
            conn.execute("DELETE FROM approvals")
            conn.execute("DELETE FROM reports")
            conn.execute("DELETE FROM analyses")
            conn.execute("DELETE FROM tasks")
        return {chr(20219)+chr(21153): t_cnt, chr(30740)+chr(21028): an_cnt, chr(23457)+chr(25209): a_cnt, chr(25253)+chr(21578): r_cnt}

    def delete_non_demo_events(self, retained_event_ids: tuple[str, ...]) -> list[str]:
        """删除非原始演示事件及其关联记录，并返回已删除任务 ID。"""
        placeholders = ",".join("?" for _ in retained_event_ids)
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT task_id FROM tasks WHERE event_id NOT IN ({placeholders})", retained_event_ids
            ).fetchall()
            task_ids = [str(row["task_id"]) for row in rows]
            if not task_ids:
                return []
            task_placeholders = ",".join("?" for _ in task_ids)
            for table_name in ("collaboration_records", "approvals", "reports", "analyses"):
                connection.execute(f"DELETE FROM {table_name} WHERE task_id IN ({task_placeholders})", task_ids)
            connection.execute(f"DELETE FROM tasks WHERE task_id IN ({task_placeholders})", task_ids)
        return task_ids
        """创建待处理任务并保存事件原文。"""
        task_id = str(uuid4())
        now = beijing_now().isoformat()
        try:
            with self._connect() as connection:
                connection.execute(
                    """INSERT INTO tasks(task_id, event_id, event_raw, event_version, status,
                    app_version, rule_version, prompt_version, model_name, run_mode, analysis_source, fallback_reason,
                    created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        task_id, event.event_id, _serialize(event), event_version, TaskStatus.PENDING.value,
                        *self._audit_values(audit), now, now,
                    ),
                )
        except sqlite3.IntegrityError as error:
            if "tasks.event_id" not in str(error):
                raise
            raise DuplicateEventError(event.event_id) from error
        return {
            "task_id": task_id,
            "event_id": event.event_id,
            "status": TaskStatus.PENDING,
            "updated_at": now,
            "audit": audit.model_dump(),
        }

    def get_task(self, task_id: str) -> dict | None:
        """读取任务的基础元数据。"""
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
        if row is None:
            return None
        return {
            "task_id": row["task_id"],
            "event_id": row["event_id"],
            "status": TaskStatus(row["status"]),
            "updated_at": row["updated_at"],
            "current_assignee": row["current_assignee"],
            "disposition_result": row["disposition_result"],
            "disposition_operator": row["disposition_operator"],
            "analysis_failure_reason": row["analysis_failure_reason"],
            "audit": self._audit_from_row(row),
        }

    def mark_analysis_failed(self, task_id: str, reason: str) -> dict:
        """将任务标记为研判失败并保存不含敏感数据的错误摘要。"""
        now = beijing_now().isoformat()
        with self._connect() as connection:
            cursor = connection.execute(
                """UPDATE tasks SET status = ?, analysis_failure_reason = ?, updated_at = ?
                WHERE task_id = ?""",
                (TaskStatus.ANALYSIS_FAILED.value, reason, now, task_id),
            )
        if cursor.rowcount != 1:
            raise KeyError(f"任务不存在: {task_id}")
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"任务不存在: {task_id}")
        return task

    def prepare_analysis_retry(self, task_id: str) -> dict:
        """将允许重新研判的任务恢复为待分析，并清除旧失败原因。"""
        now = beijing_now().isoformat()
        with self._connect() as connection:
            cursor = connection.execute(
                """UPDATE tasks SET status = ?, analysis_failure_reason = ?, updated_at = ?
                WHERE task_id = ? AND status IN (?, ?)""",
                (
                    TaskStatus.PENDING.value,
                    None,
                    now,
                    task_id,
                    TaskStatus.ANALYSIS_FAILED.value,
                    TaskStatus.AWAITING_APPROVAL.value,
                ),
            )
        if cursor.rowcount != 1:
            raise KeyError(f"任务不存在或不允许重新研判: {task_id}")
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"任务不存在: {task_id}")
        return task

    def assign_task(
        self, task_id: str, previous_assignee: str, current_assignee: str, operator: str
    ) -> dict:
        """原子改派任务并追加一条负责人变更记录。"""
        now = beijing_now().isoformat()
        with self._connect() as connection:
            cursor = connection.execute(
                """UPDATE tasks SET current_assignee = ?, updated_at = ?
                WHERE task_id = ? AND current_assignee = ?""",
                (current_assignee, now, task_id, previous_assignee),
            )
            if cursor.rowcount != 1:
                raise KeyError(f"任务不存在或负责人已变更: {task_id}")
            self._append_collaboration_record(
                connection,
                task_id,
                CollaborationAction.ASSIGNMENT.value,
                operator,
                previous_assignee,
                current_assignee,
                None,
                now,
            )
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"任务不存在: {task_id}")
        return task

    def append_note(self, task_id: str, operator: str, content: str) -> dict:
        """原子追加一条任何本地操作人都可见的跟进备注。"""
        now = beijing_now().isoformat()
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE tasks SET updated_at = ? WHERE task_id = ?", (now, task_id)
            )
            if cursor.rowcount != 1:
                raise KeyError(f"任务不存在: {task_id}")
            self._append_collaboration_record(
                connection,
                task_id,
                CollaborationAction.NOTE.value,
                operator,
                None,
                None,
                content,
                now,
            )
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"任务不存在: {task_id}")
        return task

    def update_disposition_result(self, task_id: str, status: TaskStatus, operator: str) -> dict:
        """直接覆盖本地任务的当前处置方式和操作人且不保存历史。"""
        now = beijing_now().isoformat()
        with self._connect() as connection:
            cursor = connection.execute(
                """UPDATE tasks SET status = ?, disposition_result = NULL, disposition_operator = ?, updated_at = ?
                WHERE task_id = ?""",
                (status.value, operator, now, task_id),
            )
            if cursor.rowcount != 1:
                raise KeyError(f"任务不存在: {task_id}")
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"任务不存在: {task_id}")
        return task

    def _append_collaboration_record(
        self,
        connection: sqlite3.Connection,
        task_id: str,
        action_type: str,
        operator: str,
        previous_assignee: str | None,
        current_assignee: str | None,
        content: str | None,
        created_at: str,
    ) -> None:
        """向当前 SQLite 事务追加不可编辑的协作时间线记录。"""
        connection.execute(
            """INSERT INTO collaboration_records(
            task_id, action_type, operator, previous_assignee, current_assignee, content, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (task_id, action_type, operator, previous_assignee, current_assignee, content, created_at),
        )

    def _update_status(self, task_id: str, status: TaskStatus) -> dict:
        """更新指定任务的状态和更新时间。"""
        now = beijing_now().isoformat()
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE tasks SET status = ?, updated_at = ? WHERE task_id = ?", (status.value, now, task_id)
            )
        if cursor.rowcount != 1:
            raise KeyError(f"任务不存在: {task_id}")
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"任务不存在: {task_id}")
        return task

    def save_analysis_and_update_status(
        self, task_id: str, analysis: AnalysisResult, status: TaskStatus, audit: AuditMetadata
    ) -> dict:
        """在同一 SQLite 事务中保存研判并写入最终任务状态。"""
        if status not in {TaskStatus.AWAITING_APPROVAL, TaskStatus.COMPLETED}:
            raise ValueError("研判结果状态必须为待人工审批或已关闭")
        now = beijing_now().isoformat()
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO analyses(task_id, analysis_raw, analysis_version,
                app_version, rule_version, prompt_version, model_name, run_mode, analysis_source, fallback_reason, created_at)
                VALUES (?, ?, 'analysis-v1', ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET analysis_raw = excluded.analysis_raw,
                analysis_version = excluded.analysis_version, app_version = excluded.app_version,
                rule_version = excluded.rule_version, prompt_version = excluded.prompt_version,
                model_name = excluded.model_name, run_mode = excluded.run_mode,
                analysis_source = excluded.analysis_source,
                fallback_reason = excluded.fallback_reason, created_at = excluded.created_at""",
                (task_id, _serialize(analysis), *self._audit_values(audit), now),
            )
            cursor = connection.execute(
                "UPDATE tasks SET status = ?, updated_at = ? WHERE task_id = ?", (status.value, now, task_id)
            )
            if cursor.rowcount != 1:
                raise KeyError(f"任务不存在: {task_id}")
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"任务不存在: {task_id}")
        return task

    def save_approval(
        self, task_id: str, approval: ApprovalRequest, audit: AuditMetadata, approval_version: str = "approval-v1"
    ) -> None:
        """追加保存一条人工审批审计记录。"""
        with self._connect() as connection:
            self._save_approval_in_transaction(connection, task_id, approval, audit, approval_version)

    def save_approval_and_update_status(
        self,
        task_id: str,
        approval: ApprovalRequest,
        status: TaskStatus,
        audit: AuditMetadata,
        approval_version: str = "approval-v1",
    ) -> dict:
        """在同一 SQLite 事务中保存审批审计并将任务更新为允许的终态。"""
        if status not in {TaskStatus.SIMULATED_REMEDIATION, TaskStatus.HUMAN_REVIEW}:
            raise ValueError("审批结果状态必须为已模拟处置或人工复核")
        now = beijing_now().isoformat()
        with self._connect() as connection:
            self._save_approval_in_transaction(connection, task_id, approval, audit, approval_version, now)
            cursor = connection.execute(
                """UPDATE tasks SET status = ?, disposition_result = ?, disposition_operator = ?, updated_at = ?
                WHERE task_id = ?""",
                (
                    status.value,
                    approval.comment if status == TaskStatus.SIMULATED_REMEDIATION else None,
                    approval.approver,
                    now,
                    task_id,
                ),
            )
            if cursor.rowcount != 1:
                raise KeyError(f"任务不存在: {task_id}")
            self._append_collaboration_record(
                connection,
                task_id,
                (
                    CollaborationAction.SIMULATED_REMEDIATION.value
                    if status == TaskStatus.SIMULATED_REMEDIATION
                    else CollaborationAction.APPROVAL.value
                ),
                approval.approver,
                None,
                None,
                approval.comment,
                now,
            )
        task = self.get_task(task_id)
        if task is None:
            raise KeyError(f"任务不存在: {task_id}")
        return task

    def _save_approval_in_transaction(
        self,
        connection: sqlite3.Connection,
        task_id: str,
        approval: ApprovalRequest,
        audit: AuditMetadata,
        approval_version: str,
        created_at: str | None = None,
    ) -> None:
        """向调用方提供的 SQLite 事务追加一条审批审计记录。"""
        now = created_at or beijing_now().isoformat()
        connection.execute(
            """INSERT INTO approvals(task_id, approval_raw, approval_version,
            app_version, rule_version, prompt_version, model_name, run_mode, analysis_source, fallback_reason, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (task_id, _serialize(approval), approval_version, *self._audit_values(audit), now),
        )

    def save_report(
        self, task_id: str, content: str, audit: AuditMetadata, report_version: str = "report-v1"
    ) -> None:
        """保存任务报告文本及版本信息。"""
        now = beijing_now().isoformat()
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO reports(task_id, content, report_version,
                app_version, rule_version, prompt_version, model_name, run_mode, analysis_source, fallback_reason, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET content = excluded.content,
                report_version = excluded.report_version, app_version = excluded.app_version,
                rule_version = excluded.rule_version, prompt_version = excluded.prompt_version,
                model_name = excluded.model_name, run_mode = excluded.run_mode,
                analysis_source = excluded.analysis_source,
                fallback_reason = excluded.fallback_reason, created_at = excluded.created_at""",
                (task_id, content, report_version, *self._audit_values(audit), now),
            )

    def get_task_details(self, task_id: str) -> dict:
        """读取任务及所有已持久化关联记录。"""
        with self._connect() as connection:
            task = connection.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            if task is None:
                raise KeyError(f"任务不存在: {task_id}")
            analysis = connection.execute("SELECT * FROM analyses WHERE task_id = ?", (task_id,)).fetchone()
            approvals = connection.execute(
                "SELECT * FROM approvals WHERE task_id = ? ORDER BY approval_id", (task_id,)
            ).fetchall()
            collaboration_records = connection.execute(
                "SELECT * FROM collaboration_records WHERE task_id = ? ORDER BY record_id", (task_id,)
            ).fetchall()
            report = connection.execute("SELECT * FROM reports WHERE task_id = ?", (task_id,)).fetchone()
        return {
            "task": self.get_task(task_id),
            "event": _deserialize_event(task["event_raw"]),
            "analysis": _deserialize_analysis(analysis["analysis_raw"]) if analysis else None,
            "analysis_audit": self._audit_from_row(analysis) if analysis else None,
            "approvals": [_deserialize_approval(row["approval_raw"]) for row in approvals],
            "approval_audits": [self._audit_from_row(row) for row in approvals],
            "approval_records": [
                {
                    "approval": _deserialize_approval(row["approval_raw"]),
                    "audit": self._audit_from_row(row),
                    "created_at": row["created_at"],
                }
                for row in approvals
            ],
            "collaboration_records": [
                {
                    "action_type": row["action_type"],
                    "operator": row["operator"],
                    "previous_assignee": row["previous_assignee"],
                    "current_assignee": row["current_assignee"],
                    "content": row["content"],
                    "created_at": row["created_at"],
                }
                for row in collaboration_records
            ],
            "report": (
                {
                    "content": report["content"],
                    "version": report["report_version"],
                    "audit": self._audit_from_row(report),
                }
                if report
                else None
            ),
        }

# placeholder
