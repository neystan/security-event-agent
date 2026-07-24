"""Sysmon 进程创建导出 JSON 的本地模拟解析器。"""

import json
from datetime import datetime
from typing import Any

from app.core.time_utils import beijing_now
from app.ingestion.models import LogParseError, NormalizedLog


_REQUIRED_FIELDS = ("EventID", "Image", "CommandLine", "User", "Computer")
_OPTIONAL_FIELDS = ("UtcTime", "SimulationBatch")
_PROCESS_CREATE_EVENT_ID = 1


def parse_sysmon_log(line: str) -> NormalizedLog:
    """将一条模拟 Sysmon 进程创建 JSON 转换为结构化事实。"""
    payload = _load_sysmon_payload(line)
    _validate_sysmon_payload(payload)
    fields: dict[str, object] = {
        "事件ID": _PROCESS_CREATE_EVENT_ID,
        "进程": str(payload["Image"]),
        "命令行": str(payload["CommandLine"]),
        "用户": str(payload["User"]),
        "计算机": str(payload["Computer"]),
    }
    if "SimulationBatch" in payload:
        fields["模拟批次"] = str(payload["SimulationBatch"])
    return NormalizedLog(
        source="Sysmon 进程启动",
        occurred_at=_parse_occurred_at(payload),
        aggregation_key=f"{payload['Computer']}|{payload['Image']}",
        fields=fields,
        raw_content=line,
    )


def _load_sysmon_payload(line: str) -> dict[str, Any]:
    """读取单行 JSON，并拒绝未声明字段的 Sysmon 模拟记录。"""
    try:
        payload = json.loads(line)
    except json.JSONDecodeError as error:
        raise LogParseError("Sysmon 日志不是合法 JSON") from error
    if not isinstance(payload, dict):
        raise LogParseError("Sysmon 日志必须是 JSON 对象")
    unknown_fields = set(payload).difference(_REQUIRED_FIELDS + _OPTIONAL_FIELDS)
    if unknown_fields:
        raise LogParseError(f"Sysmon 日志包含不支持字段：{sorted(unknown_fields)[0]}")
    return payload


def _validate_sysmon_payload(payload: dict[str, Any]) -> None:
    """校验 Sysmon 进程创建场景的必需字段和事件编号。"""
    for field_name in _REQUIRED_FIELDS:
        if field_name not in payload or payload[field_name] in (None, ""):
            raise LogParseError(f"Sysmon 日志缺少必要字段：{field_name}")
    if payload["EventID"] != _PROCESS_CREATE_EVENT_ID:
        raise LogParseError("Sysmon 模拟源仅支持 EventID 1 进程创建事件")


def _parse_occurred_at(payload: dict[str, Any]) -> datetime:
    """解析可选 Sysmon UTC 时间，未提供时使用本地监听时间。"""
    value = payload.get("UtcTime")
    if value is None:
        return beijing_now()
    if not isinstance(value, str):
        raise LogParseError("Sysmon 日志字段 UtcTime 必须是时间文本")
    try:
        occurred_at = datetime.fromisoformat(value)
    except ValueError as error:
        raise LogParseError("Sysmon 日志字段 UtcTime 不是 ISO 时间") from error
    if occurred_at.tzinfo is None:
        raise LogParseError("Sysmon 日志字段 UtcTime 必须包含时区")
    return occurred_at
