"""生成接近 DNS 与防火墙的本地模拟日志。"""

import json
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from app.core.time_utils import beijing_now, to_beijing_time
from app.ingestion.config import RUNTIME_LOG_DIRECTORY


def generate_network_logs(
    dns_log_path: Path | None = None,
    firewall_log_path: Path | None = None,
    occurred_at: datetime | None = None,
) -> dict[str, int]:
    """向本地文件分别追加一条 DNS 查询和防火墙拒绝连接模拟日志。"""
    dns_target = dns_log_path or RUNTIME_LOG_DIRECTORY / "dns-events.jsonl"
    firewall_target = firewall_log_path or RUNTIME_LOG_DIRECTORY / "firewall-syslog.log"
    dns_target.parent.mkdir(parents=True, exist_ok=True)
    firewall_target.parent.mkdir(parents=True, exist_ok=True)
    now = to_beijing_time(occurred_at) if occurred_at else beijing_now()
    timestamp = now.replace(microsecond=0).isoformat()
    dns_line = json.dumps(
        {
            "timestamp": timestamp,
            "client_ip": "10.0.0.20",
            "query_name": "example.test",
            "query_type": "A",
            "response_code": "NOERROR",
            "simulation_batch": uuid4().hex,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    firewall_line = (
        f'<134>1 {timestamp} fw-01 firewall - DENY [meta src="203.0.113.8" '
        'dst="10.0.0.10" spt="50000" dpt="22" proto="TCP" action="deny"]'
    )
    with dns_target.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(dns_line + "\n")
    with firewall_target.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(firewall_line + "\n")
    return {"DNS": 1, "防火墙": 1}


def main() -> None:
    """执行一次 DNS 与防火墙模拟日志生成并打印结果。"""
    result = generate_network_logs()
    print(f"已向 {RUNTIME_LOG_DIRECTORY} 追加 {result['DNS']} 条 DNS 和 {result['防火墙']} 条防火墙原始日志。")


if __name__ == "__main__":
    main()
