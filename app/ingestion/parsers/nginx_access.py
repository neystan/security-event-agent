"""Nginx access 日志解析器。"""

import re
from datetime import datetime

from app.ingestion.models import LogParseError, NormalizedLog


_NGINX_PATTERN = re.compile(
    r'(?P<ip>\d{1,3}(?:\.\d{1,3}){3}) - - \[(?P<timestamp>[^\]]+)\] '
    r'"(?P<method>[A-Z]+) (?P<path>\S+) (?P<protocol>HTTP/\d\.\d)" '
    r'(?P<status>\d{3}) (?P<size>\d+) "(?P<referer>[^"]*)" "(?P<agent>[^"]*)"'
)


def parse_nginx_access_log(line: str) -> NormalizedLog:
    """把单条 Nginx access 文本转换为结构化日志。"""
    match = _NGINX_PATTERN.fullmatch(line.strip())
    if match is None:
        raise LogParseError("Nginx 访问日志格式不合法")
    fields = {
        "来源IP": match["ip"],
        "请求方法": match["method"],
        "访问路径": match["path"],
        "协议": match["protocol"],
        "响应状态码": int(match["status"]),
        "响应大小": int(match["size"]),
        "用户代理": match["agent"],
    }
    return NormalizedLog(
        source="可疑 Web 访问",
        occurred_at=datetime.strptime(match["timestamp"], "%d/%b/%Y:%H:%M:%S %z"),
        aggregation_key=f"{match['ip']}|{match['path']}",
        fields=fields,
        raw_content=line,
    )
