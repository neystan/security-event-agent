"""生成接近网站监控程序的巡检异常原始日志。"""

from datetime import datetime
from pathlib import Path
from uuid import uuid4

from app.core.time_utils import beijing_now
from app.ingestion.config import RUNTIME_LOG_DIRECTORY


def generate_monitor_logs(log_path: Path | None = None) -> int:
    """向本地日志追加一条不访问真实网站的超时巡检文本。"""
    target = log_path or RUNTIME_LOG_DIRECTORY / "website-monitor.log"
    target.parent.mkdir(parents=True, exist_ok=True)
    timestamp = beijing_now().isoformat()
    line = f"{timestamp} monitor target=demo.local status=TIMEOUT latency_ms=5000 cert_days=3 run_id={uuid4().hex}"
    with target.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(line + "\n")
    return 1


def main() -> None:
    """执行单次网站巡检异常日志生成并打印结果。"""
    count = generate_monitor_logs()
    print(f"已向 {RUNTIME_LOG_DIRECTORY / 'website-monitor.log'} 追加 {count} 条巡检异常原始日志。")


if __name__ == "__main__":
    main()
