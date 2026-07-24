"""原始日志解析、聚合和安全事件创建服务。"""

import hashlib
from datetime import datetime, timedelta

from app.core.constants import RiskLevel
from app.core.time_utils import beijing_now
from app.ingestion.config import (
    AUTH_FAILURE_THRESHOLD,
    AUTH_FAILURE_WINDOW_SECONDS,
    MAX_RETRY_ATTEMPTS,
    RETRY_DELAYS_SECONDS,
    WEB_REQUEST_THRESHOLD,
    WEB_REQUEST_WINDOW_SECONDS,
)
from app.ingestion.models import LogParseError, NormalizedLog
from app.ingestion.parsers.auth_log import parse_auth_log
from app.ingestion.parsers.dns_log import parse_dns_log
from app.ingestion.parsers.firewall_log import parse_firewall_log
from app.ingestion.parsers.monitor_log import parse_monitor_log
from app.ingestion.parsers.nginx_access import parse_nginx_access_log
from app.ingestion.parsers.sysmon import parse_sysmon_log
from app.ingestion.parsers.waf_log import parse_waf_log
from app.ingestion.parsers.windows_security import parse_windows_security_log
from app.repositories.ingestion_repository import IngestionRepository
from app.providers.openai_compatible import CompatibleModelUnavailable
from app.schemas.event import SecurityEvent
from app.workflow import SecurityEventWorkflow


class IngestionService:
    """将已保存原始日志转换为聚合后的安全事件。"""

    def __init__(self, repository: IngestionRepository, workflow: SecurityEventWorkflow) -> None:
        """装配摄取持久化和既有安全事件工作流。"""
        self.repository = repository
        self.workflow = workflow

    def process_raw_log(self, raw_log_id: int) -> str | None:
        """解析一条原始日志，并在达到阈值时创建唯一安全事件。"""
        raw = self.repository.get_raw_log(raw_log_id)
        try:
            normalized = self._parse(str(raw["source_id"]), str(raw["content"]))
        except LogParseError as error:
            self.repository.record_parse_failure(raw_log_id, str(error))
            self._schedule_retry("解析", str(raw_log_id), str(error))
            return None
        self.repository.save_normalized_log(
            raw_log_id, str(raw["source_id"]), normalized.source, normalized.occurred_at.isoformat(), normalized.aggregation_key, normalized.fields
        )
        return self._aggregate(normalized)

    def process_due_retries(self, now: datetime | None = None) -> list[str]:
        """执行所有到期 LLM 重试，并返回本轮成功或转人工的任务 ID。"""
        current_time = now or beijing_now()
        processed_task_ids: list[str] = []
        for retry in self.repository.list_due_retries(current_time):
            stage = str(retry["处理阶段"])
            if stage == "解析":
                raw_log_id = int(retry["目标ID"])
                if int(retry["已尝试次数"]) >= MAX_RETRY_ATTEMPTS:
                    processed_task_ids.append(self._create_parse_failure_task(raw_log_id, str(retry["最后错误"])))
                    self.repository.resolve_retry(stage, str(raw_log_id))
                    continue
                self.process_raw_log(raw_log_id)
                if self.repository.get_raw_log(raw_log_id)["parse_status"] == "已解析":
                    self.repository.resolve_retry(stage, str(raw_log_id))
                continue
            if stage != "LLM":
                continue
            task_id = str(retry["目标ID"])
            if int(retry["已尝试次数"]) >= MAX_RETRY_ATTEMPTS:
                self.workflow.mark_analysis_failed(task_id, str(retry["最后错误"]))
                self.repository.resolve_retry("LLM", task_id)
                processed_task_ids.append(task_id)
                continue
            try:
                self.workflow.analyze_task(task_id, "智能模式", allow_fallback=False)
            except CompatibleModelUnavailable as error:
                delay_seconds = RETRY_DELAYS_SECONDS[int(retry["已尝试次数"])]
                self.repository.schedule_retry("LLM", task_id, str(error), delay_seconds)
            else:
                self.repository.resolve_retry("LLM", task_id)
                processed_task_ids.append(task_id)
        return processed_task_ids

    def _schedule_retry(self, stage: str, target_id: str, error_message: str) -> None:
        """依据已执行次数选择固定延迟并持久化下一次重试。"""
        try:
            retry_count = int(self.repository.get_retry(stage, target_id)["已尝试次数"])
        except KeyError:
            retry_count = 0
        self.repository.schedule_retry(stage, target_id, error_message, RETRY_DELAYS_SECONDS[retry_count])

    def _create_parse_failure_task(self, raw_log_id: int, error_message: str) -> str:
        """将无法解析的原始文本转换为可人工跟进的失败任务。"""
        raw = self.repository.get_raw_log(raw_log_id)
        event = SecurityEvent.model_validate({
            "事件ID": f"auto-parse-failure-{raw_log_id}",
            "事件类型": "日志解析失败",
            "事件描述": "监听器无法解析本地模拟原始日志，需由负责人核查。",
            "风险等级": RiskLevel.HIGH.value,
            "证据": [f"日志来源：{raw['source_id']}", f"原始内容：{raw['content']}", f"错误摘要：{error_message}"],
            "发生时间": str(raw["created_at"]),
            "来源": "本地模拟日志监听器",
        })
        created = self.workflow.create_task(event)
        self.workflow.mark_analysis_failed(created.report.task_id, error_message)
        return created.report.task_id

    def _parse(self, source_id: str, content: str) -> NormalizedLog:
        """按固定日志来源选择专用纯函数解析器。"""
        parsers = {
            "ssh": parse_auth_log,
            "nginx": parse_nginx_access_log,
            "monitor": parse_monitor_log,
            "windows_security": parse_windows_security_log,
            "waf": parse_waf_log,
            "sysmon": parse_sysmon_log,
            "dns": parse_dns_log,
            "firewall": parse_firewall_log,
        }
        try:
            return parsers[source_id](content)
        except KeyError as error:
            raise LogParseError(f"不支持的本地模拟日志来源：{source_id}") from error

    def _aggregate(self, normalized: NormalizedLog) -> str | None:
        """统计固定窗口并在首次达到阈值时创建统一事件。"""
        threshold, window_seconds = self._rule_for(normalized.source)
        started_at = self._window_started_at(normalized.occurred_at, window_seconds)
        count = self.repository.count_matching_normalized_logs(normalized.source, normalized.aggregation_key, started_at.isoformat())
        if count < threshold:
            return None
        existing_task_id = self.repository.get_aggregation_task(
            normalized.source, normalized.aggregation_key, started_at.isoformat()
        )
        if existing_task_id is not None:
            return existing_task_id
        digest = hashlib.sha256(f"{normalized.source}|{normalized.aggregation_key}|{started_at.isoformat()}".encode()).hexdigest()[:16]
        event = SecurityEvent.model_validate({
            "事件ID": f"auto-{digest}", "事件类型": normalized.source,
            "事件描述": f"监听器在固定窗口内发现 {normalized.source} 异常。",
            "风险等级": RiskLevel.MEDIUM.value,
            "证据": [*(f"{key}：{value}" for key, value in normalized.fields.items()), f"窗口命中次数：{count}"],
            "发生时间": normalized.occurred_at.isoformat(), "来源": f"本地模拟{normalized.source}日志",
            "RAG检索事实": {
                "日志来源": self._rag_log_source_for(normalized.source),
                "字段": normalized.fields,
                "聚合指标": {"窗口命中次数": count},
            },
        })
        response = self.workflow.create_task(event)
        task_id = self.repository.get_or_save_aggregation(
            normalized.source, normalized.aggregation_key, started_at.isoformat(), normalized.occurred_at.isoformat(), count, response.report.task_id
        )
        try:
            self.workflow.analyze_task(response.report.task_id, "智能模式", allow_fallback=False)
        except CompatibleModelUnavailable as error:
            self.repository.schedule_retry("LLM", response.report.task_id, str(error), RETRY_DELAYS_SECONDS[0])
        return task_id

    def _window_started_at(self, occurred_at: datetime, window_seconds: int) -> datetime:
        """将事件时间归入可重复计算的固定聚合时间桶。"""
        timestamp = int(occurred_at.timestamp())
        return datetime.fromtimestamp(timestamp - timestamp % window_seconds, tz=occurred_at.tzinfo)

    def _rule_for(self, scenario: str) -> tuple[int, int]:
        """返回每个模拟场景固定的聚合阈值和窗口秒数。"""
        if scenario in {"异常登录", "Windows 登录失败"}:
            return AUTH_FAILURE_THRESHOLD, AUTH_FAILURE_WINDOW_SECONDS
        if scenario == "可疑 Web 访问":
            return WEB_REQUEST_THRESHOLD, WEB_REQUEST_WINDOW_SECONDS
        return 1, 1

    def _rag_log_source_for(self, scenario: str) -> str:
        """将当前模拟场景映射到攻击卡约定的单一原生日志来源。"""
        return {
            "异常登录": "Linux SSH",
            "可疑 Web 访问": "Nginx Access",
            "网站巡检异常": "网站巡检",
            "Windows 登录失败": "Windows Security",
            "WAF 拦截告警": "WAF JSON",
            "Sysmon 进程启动": "Windows Sysmon",
            "DNS 查询记录": "DNS",
            "防火墙连接拒绝": "防火墙 Syslog",
        }[scenario]
