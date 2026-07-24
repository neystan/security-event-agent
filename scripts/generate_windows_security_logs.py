"""生成接近 Windows Security 4625 事件的本地模拟 JSON 日志。"""

import json
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

from app.core.time_utils import beijing_now, to_beijing_time
from app.ingestion.config import RUNTIME_LOG_DIRECTORY


def generate_windows_security_logs(log_path: Path | None = None, occurred_at: datetime | None = None) -> int:
    """向本地日志追加五条同源 Windows 失败登录 JSON。"""
    target = log_path or RUNTIME_LOG_DIRECTORY / "windows-security.jsonl"
    target.parent.mkdir(parents=True, exist_ok=True)
    now = to_beijing_time(occurred_at) if occurred_at else beijing_now()
    batch_id = uuid4().hex
    bucket_start = now.replace(microsecond=0, minute=now.minute - now.minute % 5, second=0)
    lines = [
        json.dumps(
            {
                "EventID": 4625,
                "Provider": "Microsoft-Windows-Security-Auditing",
                "TargetUserName": "alice",
                "IpAddress": "203.0.113.8",
                "Status": "0xC000006D",
                "TimeCreated": (bucket_start + timedelta(seconds=index)).isoformat(),
                "Computer": "win-01",
                "SimulationBatch": batch_id,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        for index in range(5)
    ]
    with target.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(lines) + "\n")
    return len(lines)


def main() -> None:
    """执行一次 Windows 登录失败模拟日志生成并打印结果。"""
    count = generate_windows_security_logs()
    print(f"已向 {RUNTIME_LOG_DIRECTORY / 'windows-security.jsonl'} 追加 {count} 条 Windows 登录失败原始日志。")


if __name__ == "__main__":
    main()
