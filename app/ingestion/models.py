"""监听摄取模块使用的数据结构。"""

from dataclasses import dataclass
from datetime import datetime


class LogParseError(ValueError):
    """表示一条原始日志不符合指定场景的文本格式。"""


@dataclass(frozen=True)
class LogSource:
    """描述一个固定的本地模拟日志来源。"""

    source_id: str
    display_name: str
    file_name: str
    scenario: str


@dataclass(frozen=True)
class NormalizedLog:
    """表示由专用解析器输出的统一结构化日志。"""

    source: str
    occurred_at: datetime
    aggregation_key: str
    fields: dict[str, object]
    raw_content: str
