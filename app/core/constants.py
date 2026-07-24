"""应用使用的受限枚举值。"""

from enum import Enum
from typing import Any


class RunMode(str, Enum):
    """应用运行模式。"""

    DEVELOPMENT = "development"
    TESTING = "testing"
    PRODUCTION = "production"


class AnalysisSource(str, Enum):
    """一次研判结果的实际生成来源。"""

    LOCAL_DEMO = "local_demo"
    SMART_MODEL = "smart_model"
    DEMO_FALLBACK = "demo_fallback"


class TaskStatus(str, Enum):
    """研判任务状态。"""

    PENDING = "待分析"
    AWAITING_APPROVAL = "待人工审批"
    COMPLETED = "已关闭"
    REJECTED = "已拒绝"
    SIMULATED_REMEDIATION = "已模拟处置"
    HUMAN_REVIEW = "人工复核"
    ANALYSIS_FAILED = "研判失败、待人工处理"


class RiskLevel(str, Enum):
    """安全事件风险等级。"""

    LOW = "低"
    MEDIUM = "中"
    HIGH = "高"
    CRITICAL = "严重"


class ApprovalAction(str, Enum):
    """允许的审批操作。"""

    SIMULATE_REMEDIATION = "批准模拟处置"
    HUMAN_REVIEW = "人工复核"


class CollaborationAction(str, Enum):
    """允许写入本地协作时间线的动作。"""

    ASSIGNMENT = "改派"
    NOTE = "跟进备注"
    APPROVAL = "审批"
    SIMULATED_REMEDIATION = "模拟处置"


DEFAULT_ASSIGNEE = "值班分析员"
SYSTEM_ADMINISTRATOR = "系统管理员"
PRESET_ASSIGNEES = (DEFAULT_ASSIGNEE, "漏洞处理员", SYSTEM_ADMINISTRATOR)


# 预设演示事件定义
PRESET_DEMO_EVENTS: list[dict[str, Any]] = [
    {
        "事件ID": "demo-login-001",
        "事件类型": "异常登录",
        "事件描述": "账号 alice 在非常用来源登录。",
        "风险等级": "高",
        "证据": ["主机:web-01", "来源IP:203.0.113.8", "账号:alice"],
        "发生时间": "2026-07-20T10:00:00+08:00",
        "来源": "SIEM",
    },
    {
        "事件ID": "demo-vulnerability-001",
        "事件类型": "高危漏洞告警",
        "事件描述": "边界服务发现高危漏洞暴露。",
        "风险等级": "中",
        "证据": ["主机:gateway-01", "漏洞编号:CVE-2026-0001", "端口:443"],
        "发生时间": "2026-07-20T10:05:00+08:00",
        "来源": "漏洞扫描",
    },
    {
        "事件ID": "demo-access-001",
        "事件类型": "可疑访问",
        "事件描述": "检测到短时间内连续访问受限资源。",
        "风险等级": "低",
        "证据": ["主机:api-01", "来源IP:198.51.100.20", "路径:/admin"],
        "发生时间": "2026-07-20T10:10:00+08:00",
        "来源": "访问日志",
    },
]
