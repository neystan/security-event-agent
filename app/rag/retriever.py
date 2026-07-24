"""将解析后的结构化事件事实转换为本地 RAG 查询。"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.rag.store import AttackCardStore, EmbeddingFunction, EventFilters
from app.rag.schemas import RetrievedAttackCard
from app.schemas.event import SecurityEvent


_EVENT_CATEGORY_BY_TYPE = {
    "异常登录": "身份认证",
    "可疑 Web 访问": "Web/WAF",
    "网站巡检异常": "Web/WAF",
    "Windows 登录失败": "身份认证",
    "WAF 拦截告警": "Web/WAF",
    "Sysmon 进程启动": "终端",
    "DNS 查询记录": "网络",
    "防火墙连接拒绝": "网络",
}
_SUBJECT_FIELDS = ("账号", "用户", "用户名", "目标账号", "TargetUserName", "User")
_OBJECT_FIELDS = ("主机", "计算机", "目标主机", "域名", "查询域名", "请求路径", "进程", "Image")
_NETWORK_FIELDS = ("来源IP", "客户端IP", "源IP", "目的IP", "端口", "源端口", "目的端口", "协议")
_RESULT_FIELDS = ("登录结果", "状态", "处置结果", "响应码", "HTTP状态", "action")


def _render_fields(fields: Mapping[str, object], field_names: tuple[str, ...]) -> str:
    """按预定义字段顺序将已解析的事实渲染为稳定中文文本。"""
    return "；".join(f"{field_name}：{fields[field_name]}" for field_name in field_names if field_name in fields) or "无"


def build_retrieval_query(
    *,
    event_type: str,
    source: str,
    fields: Mapping[str, object],
    aggregation: Mapping[str, object],
) -> str:
    """只使用标准化事实按固定顺序构造 RAG 查询文本。"""
    known_fields = set(_SUBJECT_FIELDS + _OBJECT_FIELDS + _NETWORK_FIELDS + _RESULT_FIELDS)
    other_fields = {key: fields[key] for key in sorted(fields) if key not in known_fields}
    other_text = "；".join(f"{key}：{value}" for key, value in other_fields.items()) or "无"
    aggregation_text = "；".join(f"{key}：{aggregation[key]}" for key in sorted(aggregation)) or "无"
    return "\n".join(
        [
            f"事件类别：{event_type}",
            f"日志来源：{source}",
            f"主体信息：{_render_fields(fields, _SUBJECT_FIELDS)}",
            f"客体信息：{_render_fields(fields, _OBJECT_FIELDS)}",
            f"网络信息：{_render_fields(fields, _NETWORK_FIELDS)}",
            f"行为结果：{_render_fields(fields, _RESULT_FIELDS)}",
            f"其他事实：{other_text}",
            f"聚合指标：{aggregation_text}",
        ]
    )


class AttackCardRetriever:
    """使用事件结构化事实查询完整攻击卡的协调器。"""

    def __init__(self, store: AttackCardStore, embedding_function: EmbeddingFunction) -> None:
        """保存本地攻击卡存储和嵌入接口。"""
        self._store = store
        self._embedding_function = embedding_function

    def retrieve(self, event: SecurityEvent, facts: Mapping[str, object]) -> list[RetrievedAttackCard]:
        """从标准化字段与聚合指标召回最多三张完整攻击卡。"""
        source = facts.get("日志来源")
        fields = facts.get("字段")
        aggregation = facts.get("聚合指标")
        if not isinstance(source, str) or not source:
            raise ValueError("RAG 检索事实缺少日志来源。")
        if not isinstance(fields, Mapping) or not isinstance(aggregation, Mapping):
            raise ValueError("RAG 检索事实必须包含字段和聚合指标对象。")
        category = facts.get("攻击类别") or _EVENT_CATEGORY_BY_TYPE.get(event.event_type)
        if not isinstance(category, str) or not category:
            raise ValueError(f"事件类型“{event.event_type}”未配置 RAG 攻击类别。")
        query_text = build_retrieval_query(
            event_type=event.event_type,
            source=source,
            fields=fields,
            aggregation=aggregation,
        )
        query_vector = self._embedding_function.encode([query_text])[0]
        return self._store.query(query_vector, EventFilters(category=category, log_source=source))
