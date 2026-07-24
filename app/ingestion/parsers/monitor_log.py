"""网站巡检文本日志解析器。"""

import re
from datetime import datetime

from app.ingestion.models import LogParseError, NormalizedLog


_MONITOR_PATTERN = re.compile(
    r"(?P<timestamp>\S+) monitor target=(?P<target>\S+) status=(?P<status>\S+) "
    r"latency_ms=(?P<latency>\d+) cert_days=(?P<cert_days>-?\d+)(?: run_id=(?P<run_id>[\w-]+))?"
)


def parse_monitor_log(line: str) -> NormalizedLog:
    """把单条巡检文本转换为结构化日志。"""
    match = _MONITOR_PATTERN.fullmatch(line.strip())
    if match is None:
        raise LogParseError("巡检日志格式不合法")
    fields = {
        "目标": match["target"],
        "巡检状态": match["status"],
        "响应耗时毫秒": int(match["latency"]),
        "证书剩余天数": int(match["cert_days"]),
    }
    if match["run_id"] is not None:
        fields["模拟批次"] = match["run_id"]
    return NormalizedLog(
        source="网站巡检异常",
        occurred_at=datetime.fromisoformat(match["timestamp"]),
        aggregation_key=f"{match['target']}|{match['status']}",
        fields=fields,
        raw_content=line,
    )
