"""本地模拟日志监听的固定配置。"""

import os
from pathlib import Path

from app.ingestion.models import LogSource


PROJECT_ROOT = Path(__file__).resolve().parents[2]
RUNTIME_LOG_DIRECTORY = Path(
    os.environ.get("SECURITY_AGENT_RUNTIME_LOG_DIRECTORY", PROJECT_ROOT / "runtime" / "logs")
)
DEFAULT_DATABASE_PATH = PROJECT_ROOT / "data" / "events.db"
POLLING_INTERVAL_SECONDS = 1
RETRY_DELAYS_SECONDS = (5, 15, 30)
MAX_RETRY_ATTEMPTS = len(RETRY_DELAYS_SECONDS)
AUTH_FAILURE_WINDOW_SECONDS = 5 * 60
AUTH_FAILURE_THRESHOLD = 5
WEB_REQUEST_WINDOW_SECONDS = 2 * 60
WEB_REQUEST_THRESHOLD = 3
MONITOR_CERTIFICATE_WARNING_DAYS = 7

LOG_SOURCES = (
    LogSource("ssh", "异常登录日志", "auth.log", "异常登录"),
    LogSource("nginx", "可疑 Web 访问日志", "nginx-access.log", "可疑 Web 访问"),
    LogSource("monitor", "网站巡检日志", "website-monitor.log", "网站巡检异常"),
    LogSource("windows_security", "Windows 登录失败日志", "windows-security.jsonl", "Windows 登录失败"),
    LogSource("waf", "WAF 拦截告警日志", "waf-events.jsonl", "WAF 拦截告警"),
    LogSource("sysmon", "Sysmon 进程启动日志", "sysmon-events.jsonl", "Sysmon 进程启动"),
    LogSource("dns", "DNS 查询日志", "dns-events.jsonl", "DNS 查询记录"),
    LogSource("firewall", "防火墙拒绝连接日志", "firewall-syslog.log", "防火墙连接拒绝"),
)
