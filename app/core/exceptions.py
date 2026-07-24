"""应用可识别的领域异常。"""


class SecurityAgentError(Exception):
    """安全研判 Agent 的基础异常。"""


class ApprovalError(SecurityAgentError):
    """审批请求不满足业务规则时引发。"""


class DuplicateEventError(SecurityAgentError):
    """事件 ID 已被持久化，不能再次创建同一事件时引发。"""

    def __init__(self, event_id: str) -> None:
        """保留冲突事件 ID，供 HTTP 边界生成可读响应。"""
        self.event_id = event_id
        super().__init__(f"事件ID“{event_id}”已存在，请使用新的事件ID。")


class EmptySummaryReportError(ValueError):
    """表示指定状态下没有可生成汇总报告的事件。"""

    def __init__(self, tab: str) -> None:
        """保存空报告对应的中文状态范围。"""
        super().__init__("该状态下暂无事件")
        self.tab = tab
