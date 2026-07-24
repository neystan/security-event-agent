"""生成接近 Nginx access 的可疑访问原始日志。"""

from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

from app.core.time_utils import beijing_now, to_beijing_time
from app.ingestion.config import RUNTIME_LOG_DIRECTORY


def generate_web_logs(log_path: Path | None = None, occurred_at: datetime | None = None) -> int:
    """向本地日志追加三条同源可疑路径访问文本。"""
    target = log_path or RUNTIME_LOG_DIRECTORY / "nginx-access.log"
    target.parent.mkdir(parents=True, exist_ok=True)
    now = to_beijing_time(occurred_at) if occurred_at else beijing_now()
    batch_id = uuid4().hex
    now = now.replace(microsecond=0)
    bucket_start = now.replace(minute=now.minute - now.minute % 2, second=0)
    lines = [
        f'203.0.113.8 - - [{(bucket_start + timedelta(seconds=index)).strftime("%d/%b/%Y:%H:%M:%S %z")}] '
        f'"GET /admin/../../etc/passwd HTTP/1.1" 404 153 "-" "Security-Test-{batch_id}"'
        for index in range(3)
    ]
    with target.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(lines) + "\n")
    return len(lines)


def main() -> None:
    """执行单次可疑 Web 访问日志生成并打印结果。"""
    count = generate_web_logs()
    print(f"已向 {RUNTIME_LOG_DIRECTORY / 'nginx-access.log'} 追加 {count} 条可疑访问原始日志。")


if __name__ == "__main__":
    main()
