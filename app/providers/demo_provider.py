"""断网可用的本地演示研判规则。"""

from app.core.constants import RiskLevel
from app.schemas.analysis import AnalysisResult
from app.schemas.event import SecurityEvent


class DemoAnalysisProvider:
    """为三类预置规则及其他事件的保守兜底提供确定性本地研判。"""

    def analyze(self, event: SecurityEvent, evidence_summary: list[str]) -> tuple[AnalysisResult, bool]:
        """按事件类型返回本地规则研判与审批决策。"""
        rules = {
            "异常登录": (
                RiskLevel.HIGH,
                "检测到异常登录，需由人工确认账号活动是否授权。",
                ["冻结当前会话", "通知账号负责人核验登录行为"],
                True,
            ),
            "高危漏洞告警": (
                RiskLevel.MEDIUM,
                "检测到高危漏洞告警，演示规则建议纳入修复跟踪。",
                ["核验受影响资产版本", "安排补丁修复并复测"],
                False,
            ),
            "可疑访问": (
                RiskLevel.LOW,
                "检测到可疑访问，演示规则建议保留记录并持续观察。",
                ["保留访问日志", "关注同来源后续访问行为"],
                False,
            ),
        }
        risk_level, conclusion, recommendations, requires_approval = rules.get(
            event.event_type,
            (
                RiskLevel.HIGH,
                "未匹配预置演示规则，已采用保守本地研判，需人工复核。",
                ["保留原始证据并人工复核", "在授权流程内确认后续处置"],
                True,
            ),
        )
        analysis = AnalysisResult.model_validate(
            {
                "事件ID": event.event_id,
                "研判结论": conclusion,
                "风险等级": risk_level.value,
                "证据摘要": evidence_summary or ["未提供可关联证据"],
                "处置建议": recommendations,
            }
        )
        return analysis, requires_approval
