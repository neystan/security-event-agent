"""项目统一使用北京时间的时间工具。"""

from datetime import datetime
from zoneinfo import ZoneInfo


BEIJING_TIMEZONE = ZoneInfo("Asia/Shanghai")


def beijing_now() -> datetime:
    """返回当前带北京时间时区的时间。"""
    return datetime.now(BEIJING_TIMEZONE)


def to_beijing_time(value: datetime) -> datetime:
    """将有时区或无时区的时间统一转换为北京时间。"""
    if value.tzinfo is None:
        return value.replace(tzinfo=BEIJING_TIMEZONE)
    return value.astimezone(BEIJING_TIMEZONE)


def normalize_timestamp_text(value: str) -> str:
    """将可解析的 ISO 时间文本转换为北京时间，其他文本保持不变。"""
    try:
        return to_beijing_time(datetime.fromisoformat(value)).isoformat()
    except ValueError:
        return value
