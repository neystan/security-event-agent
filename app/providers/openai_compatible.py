"""兼容 OpenAI 聊天接口的受限安全事件研判适配器。"""

import json
from collections.abc import Callable
from typing import Any

from pydantic import ValidationError

from app.core.config import Settings
from app.core.constants import AnalysisSource, RiskLevel
from app.rag.retriever import AttackCardRetriever
from app.schemas.analysis import AnalysisResult
from app.schemas.event import SecurityEvent


SDK_TIMEOUT_SECONDS = 15.0
SDK_MAX_RETRIES = 1


def _normalize_known_attack_card_aliases(payload: object) -> object:
    """仅将兼容模型常见的两种攻击卡驼峰字段转为既定中文契约。"""
    if not isinstance(payload, dict):
        return payload
    normalized_payload = dict(payload)
    matched_cards = normalized_payload.get("匹配攻击卡")
    if isinstance(matched_cards, dict):
        matched_cards = [matched_cards]
    elif not isinstance(matched_cards, list):
        return normalized_payload
    normalized_cards: list[object] = []
    for item in matched_cards:
        if not isinstance(item, dict):
            normalized_cards.append(item)
            continue
        normalized_card = dict(item)
        for camel_case_key, chinese_key in (("cardId", "卡片编号"), ("matchedEvidence", "命中证据")):
            if camel_case_key not in normalized_card:
                continue
            if chinese_key in normalized_card and normalized_card[camel_case_key] != normalized_card[chinese_key]:
                continue
            normalized_card[chinese_key] = normalized_card.pop(camel_case_key)
        normalized_cards.append(normalized_card)
    normalized_payload["匹配攻击卡"] = normalized_cards
    return normalized_payload


def _format_validation_error(error: ValidationError) -> str:
    """将首个 Pydantic 校验位置转换为不含模型原文的中文失败摘要。"""
    details = error.errors()
    if not details:
        return "智能模型返回结果字段校验失败"
    first_error = details[0]
    location = ".".join(str(part) for part in first_error["loc"])
    error_type = str(first_error["type"])
    reason = {
        "extra_forbidden": "不允许的额外字段",
        "missing": "缺少必填字段",
        "list_type": "应为数组",
        "string_type": "应为字符串",
        "enum": "值不在允许范围",
    }.get(error_type, "字段格式不符合约定")
    return f"智能模型返回结果字段校验失败：{location}（{reason}）"


class CompatibleModelUnavailable(RuntimeError):
    """表示智能模型不可用且应由工作流回退到演示模式。"""

    def __init__(self, reason: str) -> None:
        """保存可审计且不含敏感信息的中文回退原因。"""
        super().__init__(reason)
        self.reason = reason


class RagKnowledgeUnavailable(CompatibleModelUnavailable):
    """表示本地攻击卡未覆盖当前事件，必须转交人工处理。"""


class OpenAICompatibleProvider:
    """仅通过 OpenAI Python SDK 调用用户配置的兼容模型接口。"""

    def __init__(
        self,
        settings: Settings,
        client_factory: Callable[..., Any] | None = None,
        retriever: AttackCardRetriever | None = None,
    ) -> None:
        """保存兼容接口配置和可替换的 SDK 客户端工厂。"""
        self.settings = settings
        self.client_factory = client_factory or self._create_sdk_client
        self.retriever = retriever

    def analyze(self, event: SecurityEvent, evidence_summary: list[str]) -> tuple[AnalysisResult, bool]:
        """请求严格 JSON 研判结果并在不可用时抛出安全回退信号。"""
        self._validate_configuration()
        if event.rag_facts is None:
            raise CompatibleModelUnavailable("智能模式需要解析后的结构化事件事实")
        if self.retriever is None:
            raise CompatibleModelUnavailable("本地 RAG 检索器未配置")
        try:
            retrieved_cards = self.retriever.retrieve(
                event,
                event.rag_facts.model_dump(by_alias=True, mode="json"),
            )
            if not retrieved_cards:
                raise RagKnowledgeUnavailable("本地 RAG 攻击卡未覆盖该事件，等待人工处理")
            client = self.client_factory(base_url=self.settings.llm_base_url, api_key=self.settings.llm_api_key)
            response = client.chat.completions.create(
                model=self.settings.llm_model,
                temperature=0,
                messages=self._build_messages(event, retrieved_cards),
            )
            content = response.choices[0].message.content
        except RagKnowledgeUnavailable:
            raise
        except Exception as error:
            raise CompatibleModelUnavailable("智能模型请求失败") from error
        if not isinstance(content, str):
            raise CompatibleModelUnavailable("智能模型返回非 JSON 内容")
        try:
            payload = json.loads(content)
        except json.JSONDecodeError as error:
            raise CompatibleModelUnavailable("智能模型返回非 JSON 内容") from error
        try:
            analysis = AnalysisResult.model_validate(_normalize_known_attack_card_aliases(payload))
        except ValidationError as error:
            raise CompatibleModelUnavailable(_format_validation_error(error)) from error
        if analysis.event_id != event.event_id:
            raise CompatibleModelUnavailable("智能模型返回事件ID不一致")
        analysis = analysis.model_copy(update={"analysis_source": AnalysisSource.SMART_MODEL})
        return analysis, analysis.risk_level in {RiskLevel.HIGH, RiskLevel.CRITICAL}

    def _validate_configuration(self) -> None:
        """确认兼容接口地址、密钥和模型名均已配置。"""
        if (
            not self.settings.llm_base_url
            or not self.settings.llm_base_url.strip()
            or not self.settings.llm_api_key
            or not self.settings.llm_api_key.strip()
            or not self.settings.llm_model.strip()
            or self.settings.llm_model == "未配置模型"
        ):
            raise CompatibleModelUnavailable("智能模式缺少兼容接口配置")

    def _create_sdk_client(self, *, base_url: str, api_key: str) -> Any:
        """延迟导入 OpenAI SDK 并以兼容接口地址和密钥创建客户端。"""
        from openai import OpenAI

        return OpenAI(
            base_url=base_url,
            api_key=api_key,
            timeout=SDK_TIMEOUT_SECONDS,
            max_retries=SDK_MAX_RETRIES,
        )

    def _build_messages(self, event: SecurityEvent, retrieved_cards: list[Any]) -> list[dict[str, str]]:
        """构造只含结构化事件事实与完整攻击卡的严格 JSON 提示。"""
        if event.rag_facts is None:
            raise CompatibleModelUnavailable("智能模式需要解析后的结构化事件事实")
        user_payload = {
            "事件事实": {
                "事件ID": event.event_id,
                "事件类型": event.event_type,
                **event.rag_facts.model_dump(by_alias=True, mode="json"),
            },
            "召回攻击卡": [item.card.retrieval_text() for item in retrieved_cards[:3]],
        }
        return [
            {
                "role": "system",
                "content": (
                    "你只进行模拟安全事件研判，不输出扫描、命令或任何处置动作。"
                    "只能依据事件事实和召回攻击卡研判，不得引用原始日志或未提供的事实。"
                    "仅返回一个 JSON 对象，且必须且只能包含事件ID、研判结论、风险等级、证据摘要、处置建议、"
                    "匹配攻击卡、风险变化依据七个中文字段。"
                    '匹配攻击卡必须为数组，每项仅用{"卡片编号":"卡片ID","命中证据":["事实"]}；风险变化依据为字符串数组。'
                    "风险等级只能是低、中、高、严重；证据摘要和处置建议均为非空字符串数组。"
                ),
            },
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ]
