"""WAF JSON 行日志的本地模拟解析器。"""

import json
from datetime import datetime
from typing import Any

from app.ingestion.models import LogParseError, NormalizedLog


_REQUIRED_FIELDS = ("timestamp", "client_ip", "request_path", "rule_id", "action", "severity")
_OPTIONAL_FIELDS = ("simulation_batch",)
_ACTION_RESULTS = {"blocked": "拦截", "denied": "拦截", "alert": "告警"}


def parse_waf_log(line: str) -> NormalizedLog:
    """将一条模拟 WAF 拦截或告警 JSON 转换为结构化事实。"""
    payload = _load_waf_payload(line)
    _validate_waf_payload(payload)
    action = str(payload["action"]).lower()
    fields: dict[str, object] = {
        "来源IP": str(payload["client_ip"]),
        "请求路径": str(payload["request_path"]),
        "规则编号": str(payload["rule_id"]),
        "处置结果": _ACTION_RESULTS[action],
        "严重性": str(payload["severity"]),
    }
    if "simulation_batch" in payload:
        fields["模拟批次"] = str(payload["simulation_batch"])
    return NormalizedLog(
        source="WAF 拦截告警",
        occurred_at=_parse_timestamp(payload["timestamp"]),
        aggregation_key=f"{payload['client_ip']}|{payload['request_path']}|{payload['rule_id']}|{action}",
        fields=fields,
        raw_content=line,
    )


def _load_waf_payload(line: str) -> dict[str, Any]:
    """读取单行 JSON，并拒绝未声明字段的模拟 WAF 日志。"""
    try:
        payload = json.loads(line)
    except json.JSONDecodeError as error:
        raise LogParseError("WAF 日志不是合法 JSON") from error
    if not isinstance(payload, dict):
        raise LogParseError("WAF 日志必须是 JSON 对象")
    unknown_fields = set(payload).difference(_REQUIRED_FIELDS + _OPTIONAL_FIELDS)
    if unknown_fields:
        raise LogParseError(f"WAF 日志包含不支持字段：{sorted(unknown_fields)[0]}")
    return payload


def _validate_waf_payload(payload: dict[str, Any]) -> None:
    """校验 WAF 记录的必需字段和支持的告警动作。"""
    for field_name in _REQUIRED_FIELDS:
        if field_name not in payload or payload[field_name] in (None, ""):
            raise LogParseError(f"WAF 日志缺少必要字段：{field_name}")
    action = payload["action"]
    if not isinstance(action, str) or action.lower() not in _ACTION_RESULTS:
        raise LogParseError("WAF 日志 action 仅支持 blocked、denied 或 alert")


def _parse_timestamp(value: object) -> datetime:
    """解析带时区的 WAF ISO 时间文本。"""
    if not isinstance(value, str):
        raise LogParseError("WAF 日志字段 timestamp 必须是时间文本")
    try:
        occurred_at = datetime.fromisoformat(value)
    except ValueError as error:
        raise LogParseError("WAF 日志字段 timestamp 不是 ISO 时间") from error
    if occurred_at.tzinfo is None:
        raise LogParseError("WAF 日志字段 timestamp 必须包含时区")
    return occurred_at
