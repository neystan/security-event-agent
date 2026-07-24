"""Linux SSH 失败登录日志解析器。"""

import re
from datetime import datetime

from app.ingestion.models import LogParseError, NormalizedLog
from app.core.time_utils import beijing_now


_AUTH_PATTERN = re.compile(
    r"(?P<month>[A-Z][a-z]{2})\s+(?P<day>\d{1,2})\s+(?P<time>\d{2}:\d{2}:\d{2})\s+"
    r"(?P<host>[\w.-]+)\s+sshd\[\d+\]: Failed password for (?P<account>[\w.-]+) "
    r"from (?P<ip>\d{1,3}(?:\.\d{1,3}){3}) port (?P<port>\d+) ssh2"
    r"(?: batch_id=(?P<batch_id>[0-9a-f]{32}))?"
)


def parse_auth_log(line: str) -> NormalizedLog:
    """把单条 SSH 失败登录文本转换为结构化日志。"""
    match = _AUTH_PATTERN.fullmatch(line.strip())
    if match is None:
        raise LogParseError("SSH 日志格式不合法")
    fields = {
        "主机": match["host"],
        "账号": match["account"],
        "来源IP": match["ip"],
        "端口": int(match["port"]),
        "登录结果": "失败",
    }
    if match["batch_id"] is not None:
        fields["模拟批次"] = match["batch_id"]
    return NormalizedLog(
        source="异常登录",
        occurred_at=_parse_occurred_at(match["month"], match["day"], match["time"]),
        aggregation_key=f"{match['host']}|{match['account']}|{match['ip']}",
        fields=fields,
        raw_content=line,
    )


def _parse_occurred_at(month: str, day: str, clock: str) -> datetime:
    """将省略年份的 Syslog 时间按本地当前年份补齐。"""
    local_now = beijing_now()
    return datetime.strptime(
        f"{local_now.year} {month} {day} {clock} {local_now.strftime('%z')}",
        "%Y %b %d %H:%M:%S %z",
    )
