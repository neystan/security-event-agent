"""RFC 5424 风格防火墙 Syslog 的本地模拟解析器。"""

import re
from datetime import datetime

from app.ingestion.models import LogParseError, NormalizedLog


_FIREWALL_PATTERN = re.compile(
    r'<(?P<priority>\d+)>1\s+(?P<timestamp>\S+)\s+(?P<host>\S+)\s+firewall\s+-\s+'
    r'(?P<decision>[A-Z]+)\s+\[meta\s+src="(?P<src>[^"]+)"\s+dst="(?P<dst>[^"]+)"\s+'
    r'spt="(?P<spt>\d+)"\s+dpt="(?P<dpt>\d+)"\s+proto="(?P<proto>[A-Za-z]+)"\s+'
    r'action="(?P<action>[A-Za-z]+)"\]'
)


def parse_firewall_log(line: str) -> NormalizedLog:
    """将一条模拟防火墙拒绝连接 Syslog 转换为结构化事实。"""
    match = _FIREWALL_PATTERN.fullmatch(line.strip())
    if match is None:
        raise LogParseError("防火墙日志格式不合法")
    _validate_denied_connection(match["decision"], match["action"])
    protocol = match["proto"].upper()
    fields: dict[str, object] = {
        "设备": match["host"],
        "来源IP": match["src"],
        "目的IP": match["dst"],
        "源端口": int(match["spt"]),
        "目的端口": int(match["dpt"]),
        "协议": protocol,
        "处置结果": "拒绝",
    }
    return NormalizedLog(
        source="防火墙连接拒绝",
        occurred_at=_parse_timestamp(match["timestamp"]),
        aggregation_key=f"{match['src']}|{match['dst']}|{match['spt']}|{match['dpt']}|{protocol}",
        fields=fields,
        raw_content=line,
    )


def _validate_denied_connection(decision: str, action: str) -> None:
    """校验防火墙记录明确表示拒绝而不是放行连接。"""
    if decision.upper() != "DENY" or action.lower() != "deny":
        raise LogParseError("防火墙模拟源仅支持 action=deny 的拒绝连接")


def _parse_timestamp(value: str) -> datetime:
    """解析带时区的 RFC 5424 时间字段。"""
    try:
        occurred_at = datetime.fromisoformat(value)
    except ValueError as error:
        raise LogParseError("防火墙日志时间不是 ISO 时间") from error
    if occurred_at.tzinfo is None:
        raise LogParseError("防火墙日志时间必须包含时区")
    return occurred_at
