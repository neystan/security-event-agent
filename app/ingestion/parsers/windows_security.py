"""Windows Security 导出 JSON 的本地模拟解析器。"""

import json
from datetime import datetime
from typing import Any

from app.core.time_utils import beijing_now
from app.ingestion.models import LogParseError, NormalizedLog


_REQUIRED_FIELDS = ("EventID", "Provider", "TargetUserName", "IpAddress", "Status")
_OPTIONAL_FIELDS = ("TimeCreated", "Computer", "SimulationBatch")
_FAILED_LOGON_EVENT_ID = 4625
_SECURITY_AUDITING_PROVIDER = "Microsoft-Windows-Security-Auditing"


def parse_windows_security_log(line: str) -> NormalizedLog:
    """将一条模拟 Windows 失败登录导出 JSON 转换为结构化事实。"""
    payload = _load_windows_payload(line)
    _validate_windows_payload(payload)
    occurred_at = _parse_occurred_at(payload)
    fields: dict[str, object] = {
        "事件ID": _FAILED_LOGON_EVENT_ID,
        "提供程序": _SECURITY_AUDITING_PROVIDER,
        "账号": str(payload["TargetUserName"]),
        "来源IP": str(payload["IpAddress"]),
        "状态码": str(payload["Status"]),
        "登录结果": "失败",
    }
    if "Computer" in payload:
        fields["计算机"] = str(payload["Computer"])
    if "SimulationBatch" in payload:
        fields["模拟批次"] = str(payload["SimulationBatch"])
    computer = str(payload.get("Computer", "未知计算机"))
    return NormalizedLog(
        source="Windows 登录失败",
        occurred_at=occurred_at,
        aggregation_key=f"{computer}|{payload['TargetUserName']}|{payload['IpAddress']}",
        fields=fields,
        raw_content=line,
    )


def _load_windows_payload(line: str) -> dict[str, Any]:
    """读取单行 JSON，并拒绝非对象形式的模拟 Windows 日志。"""
    try:
        payload = json.loads(line)
    except json.JSONDecodeError as error:
        raise LogParseError("Windows Security 日志不是合法 JSON") from error
    if not isinstance(payload, dict):
        raise LogParseError("Windows Security 日志必须是 JSON 对象")
    unknown_fields = set(payload).difference(_REQUIRED_FIELDS + _OPTIONAL_FIELDS)
    if unknown_fields:
        raise LogParseError(f"Windows Security 日志包含不支持字段：{sorted(unknown_fields)[0]}")
    return payload


def _validate_windows_payload(payload: dict[str, Any]) -> None:
    """校验失败登录场景必需字段与固定事件语义。"""
    for field_name in _REQUIRED_FIELDS:
        if field_name not in payload or payload[field_name] in (None, ""):
            raise LogParseError(f"Windows Security 日志缺少必要字段：{field_name}")
    if payload["EventID"] != _FAILED_LOGON_EVENT_ID:
        raise LogParseError("Windows Security 日志仅支持失败登录事件 ID 4625")
    if payload["Provider"] != _SECURITY_AUDITING_PROVIDER:
        raise LogParseError("Windows Security 日志提供程序不受支持")


def _parse_occurred_at(payload: dict[str, Any]) -> datetime:
    """解析可选导出时间，未提供时使用本地监听时间。"""
    value = payload.get("TimeCreated")
    if value is None:
        return beijing_now()
    if not isinstance(value, str):
        raise LogParseError("Windows Security 日志字段 TimeCreated 必须是时间文本")
    try:
        occurred_at = datetime.fromisoformat(value)
    except ValueError as error:
        raise LogParseError("Windows Security 日志字段 TimeCreated 不是 ISO 时间") from error
    if occurred_at.tzinfo is None:
        raise LogParseError("Windows Security 日志字段 TimeCreated 必须包含时区")
    return occurred_at
