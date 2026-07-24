"""安全事件从创建到报告的唯一业务流程中心。"""

from datetime import datetime
from pathlib import Path
from collections.abc import Callable
from typing import Any

from app.core.config import Settings, get_settings
from app.core.constants import (
    AnalysisSource,
    ApprovalAction,
    DEFAULT_ASSIGNEE,
    RiskLevel,
    SYSTEM_ADMINISTRATOR,
    TaskStatus,
)
from app.core.exceptions import ApprovalError, EmptySummaryReportError
from app.core.time_utils import beijing_now
from app.core.constants import PRESET_DEMO_EVENTS
from app.ingestion.config import LOG_SOURCES, RUNTIME_LOG_DIRECTORY
from app.providers.base import AnalysisProvider
from app.providers.demo_provider import DemoAnalysisProvider
from app.providers.openai_compatible import CompatibleModelUnavailable, OpenAICompatibleProvider
from app.providers.openai_compatible import RagKnowledgeUnavailable
from app.rag.catalog import AttackCardCatalog
from app.rag.retriever import AttackCardRetriever
from app.repositories.event_repository import EventRepository
from app.repositories.ingestion_repository import IngestionRepository
from app.schemas.action import ApprovalRequest
from app.schemas.analysis import AnalysisResult, TaskReport, TaskResponse
from app.schemas.audit import AuditMetadata
from app.schemas.collaboration import AssignmentRequest, DispositionResultRequest, NoteRequest
from app.schemas.event import SecurityEvent


class SecurityEventWorkflow:
    """编排安全事件任务的状态流转与持久化调用。"""

    _REPORT_TAB_STATUSES = {
        "待处理": (TaskStatus.PENDING, TaskStatus.AWAITING_APPROVAL, TaskStatus.ANALYSIS_FAILED),
        "已处理": (
            TaskStatus.COMPLETED,
            TaskStatus.SIMULATED_REMEDIATION,
            TaskStatus.HUMAN_REVIEW,
        ),
        "全部": tuple(TaskStatus),
    }

    def __init__(
        self,
        database_path: str | Path,
        settings: Settings | None = None,
        compatible_client_factory: Callable[..., Any] | None = None,
        rag_retriever: AttackCardRetriever | None = None,
        attack_card_catalog: AttackCardCatalog | None = None,
    ) -> None:
        """创建使用指定 SQLite 文件的中心工作流。"""
        self.repository = EventRepository(database_path)
        self.ingestion_repository = IngestionRepository(database_path)
        self.settings = settings or get_settings()
        self.compatible_client_factory = compatible_client_factory
        self.rag_retriever = rag_retriever
        self.attack_card_catalog = attack_card_catalog or AttackCardCatalog(Path(self.settings.rag_cards_path))

    def create_task(self, event: SecurityEvent) -> TaskResponse:
        """创建一个待处理的安全事件任务。"""
        task = self.repository.create_event(event, self._initial_audit_metadata())
        return self._response(task, "任务已创建，等待研判。")

    def create_and_analyze(self, event: SecurityEvent, analysis_mode: str = "智能模式") -> TaskResponse:
        """按页面选择统一完成任务创建和受限研判。"""
        created = self.create_task(event)
        return self.analyze_task(created.report.task_id, analysis_mode)

    def mark_analysis_failed(self, task_id: str, reason: str) -> TaskResponse:
        """记录自动智能研判最终失败的可展示错误摘要。"""
        task = self._require_task(task_id)
        self._validate_transition(task["status"], TaskStatus.ANALYSIS_FAILED)
        updated = self.repository.mark_analysis_failed(task_id, reason)
        return self._response(updated, "智能研判连续失败，等待人工处理。")

    def retry_failed_analysis(self, task_id: str, operator: str) -> TaskResponse:
        """由负责人或系统管理员重新提交失败或待审批任务给智能模型。"""
        task = self._require_task(task_id)
        self._ensure_manage_permission(task, self._required_operator(operator))
        if task["status"] not in {TaskStatus.ANALYSIS_FAILED, TaskStatus.AWAITING_APPROVAL}:
            self._validate_transition(task["status"], TaskStatus.PENDING)
        self.repository.prepare_analysis_retry(task_id)
        try:
            return self.analyze_task(task_id, "智能模式", allow_fallback=False)
        except CompatibleModelUnavailable as error:
            self.mark_analysis_failed(task_id, str(error))
            raise
    def list_tasks(self, tab: str, scope: str = "all", operator: str | None = None) -> list[dict]:
        """返回指定标签页的已完成/进行中任务摘要列表。"""
        if scope not in {"all", "mine"}:
            raise ValueError("任务范围只能是全部或我负责")
        assignee = None
        if scope == "mine":
            assignee = self._required_operator(operator)
        return self.repository.list_by_status(self._statuses_for_tab(tab), assignee)

    def get_monitoring_status(self) -> dict[str, object]:
        """返回监听器持久化心跳和各日志源游标的只读页面数据。"""
        return {
            "监听状态": self.ingestion_repository.get_status_snapshot(),
            "日志源": self.ingestion_repository.list_checkpoints(),
        }

    def list_monitoring_raw_logs(self, offset: int, limit: int) -> dict[str, object]:
        """分页读取本地持久化的原始日志，不访问真实日志来源。"""
        return self.ingestion_repository.list_raw_logs(offset, limit)

    def generate_status_summary_report(self, tab: str) -> dict[str, object]:
        """汇总指定状态的持久化研判数据并生成 Markdown，不写入数据库。"""
        details_list = self.repository.list_task_details_by_status(self._statuses_for_tab(tab))
        if not details_list:
            raise EmptySummaryReportError(tab)
        items = [self._summary_item(details) for details in details_list]
        overview: dict[str, object] = {"事件总数": len(items), "严重": 0, "高": 0, "中": 0, "低": 0}
        for item in items:
            risk_level = item["风险等级"]
            if risk_level in overview:
                overview[risk_level] = int(overview[risk_level]) + 1
        generated_at = beijing_now().isoformat()
        return {
            "报告范围": tab,
            "生成时间": generated_at,
            "风险概览": overview,
            "事件明细": items,
            "Markdown": self._build_status_summary_markdown(tab, generated_at, overview, items),
        }

    def _statuses_for_tab(self, tab: str) -> tuple[TaskStatus, ...]:
        """将页面标签转换为受限任务状态集合。"""
        try:
            return self._REPORT_TAB_STATUSES[tab]
        except KeyError as error:
            raise ValueError("报告状态只能是待处理、已处理或全部") from error

    def _summary_item(self, details: dict) -> dict[str, object]:
        """将一条持久化任务详情转换为汇总报告事件明细。"""
        task = details["task"]
        event = details["event"]
        analysis = details["analysis"]
        rag_evidence = self._rag_evidence_payload(analysis)
        follow_up_notes = [
            f"{record['operator']}：{record['content']}"
            for record in details["collaboration_records"]
            if record["action_type"] == "跟进备注" and record["content"]
        ]
        disposition_operator = task["disposition_operator"] or DEFAULT_ASSIGNEE
        if analysis is None:
            return {
                "事件ID": event.event_id,
                "事件类型": event.event_type,
                "事件描述": event.description,
                "发生时间": event.occurred_at.isoformat(),
                "来源": event.source,
                "任务状态": task["status"].value,
                "更新时间": task["updated_at"],
                "风险等级": "未评估",
                "研判结论": "尚未完成研判",
                "关键证据": [],
                "建议处置": [],
                "处置操作人": disposition_operator,
                "追加备注": follow_up_notes,
                "RAG研判依据": rag_evidence,
            }
        return {
            "事件ID": event.event_id,
            "事件类型": event.event_type,
            "事件描述": event.description,
            "发生时间": event.occurred_at.isoformat(),
            "来源": event.source,
            "任务状态": task["status"].value,
            "更新时间": task["updated_at"],
            "风险等级": analysis.risk_level.value,
            "研判结论": analysis.conclusion,
            "关键证据": analysis.evidence_summary,
            "建议处置": analysis.recommendations,
            "处置操作人": disposition_operator,
            "追加备注": follow_up_notes,
            "RAG研判依据": rag_evidence,
        }

    def _build_status_summary_markdown(
        self,
        tab: str,
        generated_at: str,
        overview: dict[str, object],
        items: list[dict[str, object]],
    ) -> str:
        """构造供运维查看的状态汇总 Markdown 正文。"""
        lines = [
            f"# {tab}异常事件汇总报告",
            "",
            f"生成时间：{generated_at}",
            f"状态：{tab}",
            "",
            "## 风险概览",
            f"- 事件总数：{overview['事件总数']}",
            f"- 严重：{overview['严重']}",
            f"- 高：{overview['高']}",
            f"- 中：{overview['中']}",
            f"- 低：{overview['低']}",
        ]
        for index, item in enumerate(items, start=1):
            lines.extend(
                [
                    "",
                    f"## 事件 {index}：{item['事件ID']}",
                    f"- 事件类型：{item['事件类型']}",
                    f"- 事件描述：{item['事件描述']}",
                    f"- 发生时间：{item['发生时间']}",
                    f"- 来源：{item['来源']}",
                    f"- 任务状态：{item['任务状态']}",
                    f"- 更新时间：{item['更新时间']}",
                    f"- 风险等级：{item['风险等级']}",
                    f"- 研判结论：{item['研判结论']}",
                    f"- 关键证据：{'；'.join(item['关键证据'])}",
                    f"- 建议处置：{'；'.join(item['建议处置'])}",
                    f"- 处置操作人：{item['处置操作人']}",
                    f"- 追加备注：{'；'.join(item['追加备注']) or '无'}",
                ]
            )
            lines.extend(self._rag_evidence_markdown_lines(item["RAG研判依据"], "###"))
        return "\n".join(lines)

    def seed_demo_events(self, preset_events: list[dict]) -> int:
        """播种预设演示事件并自动完成研判，已存在则跳过。"""
        from app.core.exceptions import DuplicateEventError
        from app.schemas.event import SecurityEvent

        seeded = 0
        for event_dict in preset_events:
            event = SecurityEvent.model_validate(event_dict)
            try:
                self.create_and_analyze(event, "演示模式")
                seeded += 1
            except DuplicateEventError:
                continue
        return seeded

    def reset_high_risk_on_startup(self) -> int:
        """应用启动时将高风险/严重的已终止任务返回待处理队列。"""
        return self.repository.reset_high_risk_terminal_events()

    def delete_all_events(self) -> dict[str, int]:
        """清空所有事件数据，用于用户重置按钮。"""
        return self.repository.delete_all_events()

    def clear_event_history(self) -> dict[str, int]:
        """清除非原始演示事件，并同步移除其监听关联引用。"""
        retained_event_ids = tuple(str(event["事件ID"]) for event in PRESET_DEMO_EVENTS)
        deleted_task_ids = self.repository.delete_non_demo_events(retained_event_ids)
        self.ingestion_repository.remove_task_references(deleted_task_ids)
        return {"已清除事件数": len(deleted_task_ids), "保留演示事件数": len(retained_event_ids)}

    def clear_monitoring_history(self) -> dict[str, int]:
        """清除监听历史并从当前本地日志文件末尾继续读取。"""
        checkpoints = []
        for source in LOG_SOURCES:
            path = RUNTIME_LOG_DIRECTORY / source.file_name
            checkpoints.append((source.source_id, str(path), path.stat().st_size if path.exists() else 0))
        return self.ingestion_repository.clear_history(checkpoints)

    def save_analysis(
        self, task_id: str, analysis: AnalysisResult, audit_metadata: AuditMetadata | None = None
    ) -> TaskResponse:
        """保存研判结论并按风险等级推进任务状态。"""
        task = self._require_task(task_id)
        if analysis.event_id != task["event_id"]:
            raise ApprovalError("研判事件与任务事件不一致")
        target_status = (
            TaskStatus.AWAITING_APPROVAL
            if analysis.risk_level in {RiskLevel.HIGH, RiskLevel.CRITICAL}
            else TaskStatus.COMPLETED
        )
        self._validate_transition(task["status"], target_status)
        task = self.repository.save_analysis_and_update_status(
            task_id, analysis, target_status, audit_metadata or self._audit_metadata_for_analysis(analysis)
        )
        message = "高风险研判等待人工审批。" if target_status == TaskStatus.AWAITING_APPROVAL else "研判完成，任务已关闭。"
        return self._response(task, message, analysis)

    def analyze_task(
        self, task_id: str, analysis_mode: str = "智能模式", allow_fallback: bool = True
    ) -> TaskResponse:
        """完成研判，并只在允许时将智能模式异常回退为本地演示。"""
        details = self.repository.get_task_details(task_id)
        event = details["event"]
        evidence_summary = self._correlate_evidence(event)
        if analysis_mode not in {"演示模式", "智能模式"}:
            raise ValueError("研判模式只能是演示模式或智能模式")
        if analysis_mode == "演示模式":
            analysis, requires_approval = DemoAnalysisProvider().analyze(event, evidence_summary)
            response = self.save_analysis(task_id, analysis, self._audit_metadata_for_analysis(analysis))
            if requires_approval != (response.report.status == TaskStatus.AWAITING_APPROVAL):
                raise ApprovalError("研判提供者审批决策与风险等级不一致")
            return response
        try:
            analysis, requires_approval = self._select_provider(event).analyze(event, evidence_summary)
            audit_metadata = self._audit_metadata_for_analysis(analysis)
        except RagKnowledgeUnavailable as error:
            return self.mark_analysis_failed(task_id, error.reason)
        except CompatibleModelUnavailable as error:
            if not allow_fallback:
                raise
            analysis, requires_approval = DemoAnalysisProvider().analyze(event, evidence_summary)
            analysis = analysis.model_copy(
                update={
                    "analysis_source": AnalysisSource.DEMO_FALLBACK,
                    "analysis_fallback_reason": error.reason,
                }
            )
            audit_metadata = self._audit_metadata_for_analysis(analysis)
        response = self.save_analysis(task_id, analysis, audit_metadata)
        if requires_approval != (response.report.status == TaskStatus.AWAITING_APPROVAL):
            raise ApprovalError("研判提供者审批决策与风险等级不一致")
        return response

    def get_task_detail_payload(self, task_id: str) -> dict[str, object]:
        """返回包含事件、真实研判模式和持久化审批审计的中文详情。"""
        details = self.repository.get_task_details(task_id)
        task = details["task"]
        audit = details["analysis_audit"] or task["audit"]
        analysis = details["analysis"]
        approval_records = []
        for record in details["approval_records"]:
            approval = record["approval"].model_dump(by_alias=True, mode="json")
            approval_records.append(
                {
                    **approval,
                    "审批时间": record["created_at"],
                    "结果状态": task["status"].value,
                    "审计信息": self._audit_payload(record["audit"]),
                }
            )
        collaboration_records = [
            {
                "动作类型": record["action_type"],
                "操作人": record["operator"],
                "原负责人": record["previous_assignee"],
                "当前负责人": record["current_assignee"],
                "内容": record["content"],
                "发生时间": record["created_at"],
            }
            for record in details["collaboration_records"]
        ]
        return {
            "任务报告": {
                "任务ID": task["task_id"],
                "事件ID": task["event_id"],
                "任务状态": task["status"].value,
                "当前负责人": task["current_assignee"],
                "研判失败原因": task["analysis_failure_reason"],
                "更新时间": task["updated_at"],
            },
            "事件": details["event"].model_dump(by_alias=True, mode="json"),
            "研判结果": analysis.model_dump(by_alias=True, mode="json") if analysis else None,
            "RAG研判依据": self._rag_evidence_payload(analysis),
            "审批记录": approval_records,
            "协作信息": {
                "当前负责人": task["current_assignee"],
                "当前处置结果": task["disposition_result"],
                "当前处置操作人": task["disposition_operator"] or DEFAULT_ASSIGNEE,
                "协作记录": collaboration_records,
            },
            "审计信息": self._audit_payload(audit),
        }

    def assign_task(self, task_id: str, request: AssignmentRequest) -> dict[str, object]:
        """校验负责人后改派待处理任务并返回最新详情。"""
        task = self._require_task(task_id)
        operator = self._required_operator(request.current_operator)
        assignee = self._required_operator(request.assignee)
        self._ensure_assignment_allowed(task)
        self._ensure_manage_permission(task, operator)
        self.repository.assign_task(task_id, task["current_assignee"], assignee, operator)
        return self.get_task_detail_payload(task_id)

    def add_note(self, task_id: str, request: NoteRequest) -> dict[str, object]:
        """允许所有本地操作人为存在任务追加不可编辑备注。"""
        operator = self._required_operator(request.current_operator)
        content = request.content.strip()
        if not content:
            raise ApprovalError("备注内容不能为空")
        self._require_task(task_id)
        self.repository.append_note(task_id, operator, content)
        return self.get_task_detail_payload(task_id)

    def update_disposition_result(
        self, task_id: str, request: DispositionResultRequest
    ) -> dict[str, object]:
        """仅允许系统管理员覆盖已处置任务的当前处置方式。"""
        task = self._require_task(task_id)
        operator = self._required_operator(request.current_operator)
        target_status = (
            TaskStatus.SIMULATED_REMEDIATION
            if request.action == ApprovalAction.SIMULATE_REMEDIATION
            else TaskStatus.HUMAN_REVIEW
        )
        if operator != SYSTEM_ADMINISTRATOR:
            raise ApprovalError("只有系统管理员可以修改处置结果")
        if task["status"] not in {TaskStatus.SIMULATED_REMEDIATION, TaskStatus.HUMAN_REVIEW}:
            raise ApprovalError("只有已处置事件可以修改处置结果")
        self.repository.update_disposition_result(task_id, target_status, operator)
        return self.get_task_detail_payload(task_id)

    def record_approval(self, task_id: str, approval: ApprovalRequest) -> TaskResponse:
        """记录人工审批并将待审批任务置为终态。"""
        task = self._require_task(task_id)
        target_status = (
            TaskStatus.SIMULATED_REMEDIATION
            if approval.action == ApprovalAction.SIMULATE_REMEDIATION
            else TaskStatus.HUMAN_REVIEW
        )
        self._validate_transition(task["status"], target_status)
        self._ensure_manage_permission(task, self._required_operator(approval.approver))
        if approval.event_id != task["event_id"]:
            raise ApprovalError("审批事件与任务事件不一致")
        analysis_audit = self.repository.get_task_details(task_id)["analysis_audit"]
        if analysis_audit is None:
            raise ApprovalError("待审批任务缺少已保存的研判审计记录")
        task = self.repository.save_approval_and_update_status(
            task_id,
            approval,
            target_status,
            AuditMetadata.model_validate(analysis_audit),
        )
        return self._response(task, "人工审批已记录。")

    def _required_operator(self, operator: str | None) -> str:
        """规范化并校验本地演示操作人或负责人名称。"""
        normalized = (operator or "").strip()
        if not normalized:
            raise ApprovalError("当前操作人不能为空")
        return normalized

    def _ensure_manage_permission(self, task: dict, operator: str) -> None:
        """确认操作人是系统管理员或当前任务负责人。"""
        if operator not in {SYSTEM_ADMINISTRATOR, task["current_assignee"]}:
            raise ApprovalError("当前操作人没有该事件的处置权限")

    def _ensure_assignment_allowed(self, task: dict) -> None:
        """拒绝对已处理任务重新分配负责人。"""
        if task["status"] not in self._REPORT_TAB_STATUSES["待处理"]:
            raise ApprovalError("已处理事件不支持此操作")

    def generate_report(self, task_id: str) -> str:
        """依据当前任务详情生成并保存纯文本报告。"""
        details = self.repository.get_task_details(task_id)
        task = details["task"]
        analysis = details["analysis"]
        audit = details["analysis_audit"] or task["audit"]
        analysis_source = AnalysisSource(audit["analysis_source"])
        is_fallback = analysis_source == AnalysisSource.DEMO_FALLBACK
        is_local_demo = analysis_source == AnalysisSource.LOCAL_DEMO
        analysis_mode = {
            AnalysisSource.SMART_MODEL: "智能模型研判",
            AnalysisSource.LOCAL_DEMO: "本地演示规则",
            AnalysisSource.DEMO_FALLBACK: "演示模式回退",
        }[analysis_source]
        lines = [
            f"任务ID：{task['task_id']}",
            f"事件ID：{details['event'].event_id}",
            f"任务状态：{task['status'].value}",
            f"事件描述：{details['event'].description}",
            f"运行模式：{audit['run_mode']}",
            f"研判模式：{analysis_mode}",
        ]
        if is_fallback:
            lines.append(f"演示模式回退原因：{audit['fallback_reason']}")
            lines.append("演示模式不联网：是（仅使用本地确定性规则）")
        elif is_local_demo:
            lines.append("本地演示规则（不联网）：是（仅使用本地确定性规则）")
        if analysis:
            lines.append(f"研判结论：{analysis.conclusion}")
            lines.append(f"研判风险：{analysis.risk_level.value}")
            lines.append(f"是否需要审批：{'是' if analysis.risk_level in {RiskLevel.HIGH, RiskLevel.CRITICAL} else '否'}")
            lines.append(f"关键证据：{'；'.join(analysis.evidence_summary)}")
            lines.append(f"建议处置：{'；'.join(analysis.recommendations)}")
        lines.extend(self._rag_evidence_markdown_lines(self._rag_evidence_payload(analysis), "##"))
        if details["approvals"]:
            lines.append(f"最近审批：{details['approvals'][-1].action.value}")
        lines.append(
            "版本信息："
            f"应用={audit['app_version']}；规则={audit['rule_version']}；"
            f"提示词={audit['prompt_version']}；模型={audit['model_name']}"
        )
        report = "\n".join(lines)
        self.repository.save_report(task_id, report, AuditMetadata.model_validate(audit))
        return report

    def _rag_evidence_payload(self, analysis: AnalysisResult | None) -> dict[str, object]:
        """把已保存的卡片编号扩展为仅供展示的本地攻击卡依据。"""
        if analysis is None or not analysis.matched_attack_cards:
            return {"说明": "暂无 RAG 研判依据", "攻击卡": [], "风险变化依据": []}
        cards = []
        for matched_card in analysis.matched_attack_cards:
            card = self.attack_card_catalog.get(matched_card.card_id)
            if card is None:
                cards.append(
                    {
                        "卡片编号": matched_card.card_id,
                        "攻击名称": "本地攻击卡资料缺失",
                        "命中证据": matched_card.matched_evidence,
                        "攻击技术": [],
                        "基准风险等级": None,
                        "风险升级条件": [],
                        "风险降级条件": [],
                        "建议处置": [],
                        "官方来源": [],
                    }
                )
                continue
            cards.append(
                {
                    "卡片编号": card.card_id,
                    "攻击名称": card.attack_name,
                    "命中证据": matched_card.matched_evidence,
                    "攻击技术": card.attack_techniques,
                    "基准风险等级": card.baseline_risk_level.value,
                    "风险升级条件": card.risk_escalation_conditions,
                    "风险降级条件": card.risk_deescalation_conditions,
                    "建议处置": card.response_recommendations,
                    "官方来源": [source.model_dump(by_alias=True, mode="json") for source in card.sources],
                }
            )
        return {"说明": "已展示本次智能研判引用的本地攻击卡。", "攻击卡": cards, "风险变化依据": analysis.risk_basis}

    def _rag_evidence_markdown_lines(self, evidence: dict[str, object], heading: str) -> list[str]:
        """将统一的 RAG 展示投影渲染为报告 Markdown 行。"""
        lines = ["", f"{heading} RAG 研判依据", str(evidence["说明"])]
        risk_basis = evidence["风险变化依据"]
        if isinstance(risk_basis, list) and risk_basis:
            lines.append(f"- 风险变化依据：{'；'.join(str(item) for item in risk_basis)}")
        cards = evidence["攻击卡"]
        if not isinstance(cards, list):
            return lines
        for card in cards:
            if not isinstance(card, dict):
                continue
            lines.extend(
                [
                    f"- 攻击卡：{card['卡片编号']}｜{card['攻击名称']}",
                    f"  - 命中证据：{'；'.join(str(item) for item in card['命中证据'])}",
                    f"  - 攻击技术：{'；'.join(str(item) for item in card['攻击技术']) or '无'}",
                    f"  - 基准风险等级：{card['基准风险等级'] or '无'}",
                    f"  - 风险升级条件：{'；'.join(str(item) for item in card['风险升级条件']) or '无'}",
                    f"  - 风险降级条件：{'；'.join(str(item) for item in card['风险降级条件']) or '无'}",
                    f"  - 建议处置：{'；'.join(str(item) for item in card['建议处置']) or '无'}",
                ]
            )
            for source in card["官方来源"]:
                lines.append(
                    f"  - 官方来源：{source['来源机构']} {source['文档版本']}｜{source['固定URL']}｜{source['定位说明']}"
                )
        return lines

    def _require_task(self, task_id: str) -> dict:
        """读取任务并在不存在时抛出清晰错误。"""
        task = self.repository.get_task(task_id)
        if task is None:
            raise KeyError(f"任务不存在: {task_id}")
        return task

    def _correlate_evidence(self, event: SecurityEvent) -> list[str]:
        """将事件来源与原始证据汇总为可审计的关联证据。"""
        return [f"关联来源：{event.source}", *[f"关联证据：{item}" for item in event.evidence]]

    def _select_provider(self, event: SecurityEvent) -> AnalysisProvider:
        """为当前事件创建由工作流统一处理回退的兼容模型提供者。"""
        return OpenAICompatibleProvider(self.settings, self.compatible_client_factory, self.rag_retriever)

    def _initial_audit_metadata(self) -> AuditMetadata:
        """为新任务记录已配置智能模式或预期演示模式回退审计。"""
        if self._requires_fallback_task_audit():
            return self._fallback_audit_metadata("智能模式缺少兼容接口配置")
        return self.settings.to_audit_metadata()

    def _fallback_audit_metadata(self, reason: str) -> AuditMetadata:
        """构造不含敏感配置的演示模式回退审计元数据。"""
        return self._make_audit_metadata(
            "演示模式回退",
            AnalysisSource.DEMO_FALLBACK,
            f"演示模式回退：{reason}",
        )

    def _successful_smart_audit_metadata(self) -> AuditMetadata:
        """构造明确表明本次智能研判未触发回退的审计元数据。"""
        return self._make_audit_metadata(
            self.settings.llm_model,
            AnalysisSource.SMART_MODEL,
            "未触发回退",
        )

    def _local_demo_audit_metadata(self) -> AuditMetadata:
        """构造直接演示研判使用的本地规则审计元数据。"""
        return self._make_audit_metadata(
            "本地演示规则",
            AnalysisSource.LOCAL_DEMO,
            None,
        )

    def _make_audit_metadata(
        self, model_name: str, analysis_source: AnalysisSource, fallback_reason: str | None
    ) -> AuditMetadata:
        """用实际研判来源和安全模型标识构造审计元数据。"""
        return AuditMetadata(
            app_version=self.settings.app_version,
            rule_version=self.settings.rule_version,
            prompt_version=self.settings.prompt_version,
            model_name=model_name,
            run_mode=self.settings.run_mode.value,
            analysis_source=analysis_source,
            fallback_reason=fallback_reason,
        )

    def _audit_metadata_for_analysis(self, analysis: AnalysisResult) -> AuditMetadata:
        """按研判结果的实际来源构造对应审计元数据。"""
        if analysis.analysis_source == AnalysisSource.SMART_MODEL:
            return self._successful_smart_audit_metadata()
        if analysis.analysis_source == AnalysisSource.DEMO_FALLBACK:
            return self._fallback_audit_metadata(analysis.analysis_fallback_reason or "智能模式不可用")
        return self._local_demo_audit_metadata()

    def _audit_payload(self, audit: dict[str, object]) -> dict[str, object]:
        """将内部审计来源转换为如实展示给页面的中文字段。"""
        return {
            "应用版本": audit["app_version"],
            "规则版本": audit["rule_version"],
            "提示词版本": audit["prompt_version"],
            "模型名": audit["model_name"],
            "运行模式": audit["run_mode"],
            "研判来源": self._analysis_source_label(str(audit["analysis_source"])),
            "回退原因": audit["fallback_reason"],
        }

    def _analysis_source_label(self, source: str) -> str:
        """把内部研判来源枚举转换为稳定的中文展示名称。"""
        return {
            AnalysisSource.LOCAL_DEMO.value: "本地演示",
            AnalysisSource.SMART_MODEL.value: "智能模式",
            AnalysisSource.DEMO_FALLBACK.value: "演示模式回退",
        }.get(source, "演示模式")

    def _requires_fallback_task_audit(self) -> bool:
        """判断新任务是否应将全缺失或无效模型名预记为演示模式回退。"""
        fields = (self.settings.llm_base_url, self.settings.llm_api_key, self.settings.llm_model)
        return (
            not self.settings.llm_model.strip()
            or self.settings.llm_model == "未配置模型"
            or all(not value or not value.strip() for value in fields)
        )

    def _validate_transition(self, current: TaskStatus, target: TaskStatus) -> None:
        """校验工作流允许的任务状态转换。"""
        allowed = {
            TaskStatus.PENDING: {TaskStatus.AWAITING_APPROVAL, TaskStatus.COMPLETED, TaskStatus.ANALYSIS_FAILED},
            TaskStatus.AWAITING_APPROVAL: {TaskStatus.SIMULATED_REMEDIATION, TaskStatus.HUMAN_REVIEW},
            TaskStatus.ANALYSIS_FAILED: {TaskStatus.PENDING},
        }
        if target not in allowed.get(current, set()):
            raise ApprovalError(f"任务当前状态“{current.value}”不允许转换为“{target.value}”")

    def _response(self, task: dict, message: str, analysis: AnalysisResult | None = None) -> TaskResponse:
        """将仓储任务元数据转换为统一响应契约。"""
        return TaskResponse.model_validate(
            {
                "任务报告": TaskReport.model_validate(
                    {
                        "任务ID": task["task_id"],
                        "事件ID": task["event_id"],
                        "任务状态": task["status"].value,
                        "更新时间": datetime.fromisoformat(task["updated_at"]),
                        "说明": message,
                    }
                ).model_dump(by_alias=True, mode="json"),
                "研判结果": analysis.model_dump(by_alias=True, mode="json") if analysis else None,
            }
        )
