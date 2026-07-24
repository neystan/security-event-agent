"""生成接近 Sysmon 进程创建事件的本地模拟 JSON 日志。"""

import json
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from app.core.time_utils import beijing_now, to_beijing_time
from app.ingestion.config import RUNTIME_LOG_DIRECTORY


def generate_endpoint_logs(log_path: Path | None = None, occurred_at: datetime | None = None) -> int:
    """向本地日志追加一条 Sysmon 进程创建模拟 JSON。"""
    target = log_path or RUNTIME_LOG_DIRECTORY / "sysmon-events.jsonl"
    target.parent.mkdir(parents=True, exist_ok=True)
    now = to_beijing_time(occurred_at) if occurred_at else beijing_now()
    line = json.dumps(
        {
            "EventID": 1,
            "Image": "C:\\Windows\\System32\\cmd.exe",
            "CommandLine": "cmd.exe /c whoami",
            "User": "DOMAIN\\alice",
            "Computer": "win-01",
            "UtcTime": now.replace(microsecond=0).isoformat(),
            "SimulationBatch": uuid4().hex,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    with target.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(line + "\n")
    return 1


def main() -> None:
    """执行一次 Sysmon 进程创建模拟日志生成并打印结果。"""
    count = generate_endpoint_logs()
    print(f"已向 {RUNTIME_LOG_DIRECTORY / 'sysmon-events.jsonl'} 追加 {count} 条 Sysmon 进程启动原始日志。")


if __name__ == "__main__":
    main()
