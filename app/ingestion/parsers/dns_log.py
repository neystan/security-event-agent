"""DNS JSON 行日志的本地模拟解析器。"""

import json
from datetime import datetime
from typing import Any

from app.ingestion.models import LogParseError, NormalizedLog


_REQUIRED_FIELDS = ("timestamp", "client_ip", "query_name", "query_type", "response_code")
_OPTIONAL_FIELDS = ("simulation_batch",)


def parse_dns_log(line: str) -> NormalizedLog:
    """将一条模拟 DNS 查询 JSON 转换为结构化事实。"""
    payload = _load_dns_payload(line)
    _validate_dns_payload(payload)
    fields: dict[str, object] = {
        "客户端IP": str(payload["client_ip"]),
        "查询域名": str(payload["query_name"]),
        "查询类型": str(payload["query_type"]),
        "响应码": str(payload["response_code"]),
    }
    if "simulation_batch" in payload:
        fields["模拟批次"] = str(payload["simulation_batch"])
    return NormalizedLog(
        source="DNS 查询记录",
        occurred_at=_parse_timestamp(payload["timestamp"]),
        aggregation_key=f"{payload['client_ip']}|{payload['query_name']}",
        fields=fields,
        raw_content=line,
    )


def _load_dns_payload(line: str) -> dict[str, Any]:
    """读取单行 JSON，并拒绝未声明字段的 DNS 模拟记录。"""
    try:
        payload = json.loads(line)
    except json.JSONDecodeError as error:
        raise LogParseError("DNS 日志不是合法 JSON") from error
    if not isinstance(payload, dict):
        raise LogParseError("DNS 日志必须是 JSON 对象")
    unknown_fields = set(payload).difference(_REQUIRED_FIELDS + _OPTIONAL_FIELDS)
    if unknown_fields:
        raise LogParseError(f"DNS 日志包含不支持字段：{sorted(unknown_fields)[0]}")
    return payload


def _validate_dns_payload(payload: dict[str, Any]) -> None:
    """校验 DNS 查询场景的必需字段。"""
    for field_name in _REQUIRED_FIELDS:
        if field_name not in payload or payload[field_name] in (None, ""):
            raise LogParseError(f"DNS 日志缺少必要字段：{field_name}")


def _parse_timestamp(value: object) -> datetime:
    """解析带时区的 DNS ISO 时间文本。"""
    if not isinstance(value, str):
        raise LogParseError("DNS 日志字段 timestamp 必须是时间文本")
    try:
        occurred_at = datetime.fromisoformat(value)
    except ValueError as error:
        raise LogParseError("DNS 日志字段 timestamp 不是 ISO 时间") from error
    if occurred_at.tzinfo is None:
        raise LogParseError("DNS 日志字段 timestamp 必须包含时区")
    return occurred_at
