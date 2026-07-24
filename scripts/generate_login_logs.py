"""生成接近 Linux SSH 的异常登录原始日志。"""

from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

from app.core.time_utils import beijing_now, to_beijing_time
from app.ingestion.config import RUNTIME_LOG_DIRECTORY


def generate_login_logs(log_path: Path | None = None, occurred_at: datetime | None = None) -> int:
    """向本地日志追加五条同源 SSH 登录失败文本。"""
    target = log_path or RUNTIME_LOG_DIRECTORY / "auth.log"
    target.parent.mkdir(parents=True, exist_ok=True)
    now = to_beijing_time(occurred_at) if occurred_at else beijing_now()
    batch_id = uuid4().hex
    now = now.replace(microsecond=0)
    bucket_start = now.replace(minute=now.minute - now.minute % 5, second=0)
    lines = [
        f"{(bucket_start + timedelta(seconds=index)).strftime('%b %d %H:%M:%S')} web-01 "
        f"sshd[{1024 + int(batch_id[:8], 16) % 900000 + index}]: Failed password for alice from 203.0.113.8 "
        f"port {10000 + int(batch_id[8:16], 16) % 50000 + index} ssh2 batch_id={batch_id}"
        for index in range(5)
    ]
    with target.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(lines) + "\n")
    return len(lines)


def main() -> None:
    """执行单次异常登录日志生成并打印结果。"""
    count = generate_login_logs()
    print(f"已向 {RUNTIME_LOG_DIRECTORY / 'auth.log'} 追加 {count} 条异常登录原始日志。")


if __name__ == "__main__":
    main()
