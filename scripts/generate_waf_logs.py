"""生成接近 WAF 拦截告警的本地模拟 JSON 日志。"""

import json
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from app.core.time_utils import beijing_now, to_beijing_time
from app.ingestion.config import RUNTIME_LOG_DIRECTORY


def generate_waf_logs(log_path: Path | None = None, occurred_at: datetime | None = None) -> int:
    """向本地日志追加一条带批次标识的 WAF 拦截 JSON。"""
    target = log_path or RUNTIME_LOG_DIRECTORY / "waf-events.jsonl"
    target.parent.mkdir(parents=True, exist_ok=True)
    now = to_beijing_time(occurred_at) if occurred_at else beijing_now()
    line = json.dumps(
        {
            "timestamp": now.replace(microsecond=0).isoformat(),
            "client_ip": "203.0.113.8",
            "request_path": "/admin/../../etc/passwd",
            "rule_id": "930120",
            "action": "blocked",
            "severity": "high",
            "simulation_batch": uuid4().hex,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    with target.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(line + "\n")
    return 1


def main() -> None:
    """执行一次 WAF 拦截模拟日志生成并打印结果。"""
    count = generate_waf_logs()
    print(f"已向 {RUNTIME_LOG_DIRECTORY / 'waf-events.jsonl'} 追加 {count} 条 WAF 拦截原始日志。")


if __name__ == "__main__":
    main()
