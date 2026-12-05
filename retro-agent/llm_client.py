"""轻量 LLM 客户端：给对话层用（意图识别 / 步骤改写 / 追问回答）。

与 agent_runtime.RetrosynthesisAgent 的区别：这里不做化学解析，只负责
“读配置 → 发消息 → 拿文本/JSON”，因此不依赖引擎，也不受引擎异常影响。
每次调用都重新读 config/settings.json，设置页改 Key 后立即生效。
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict

from config_store import get_llm_settings

NO_KEY_MESSAGE = (
    "尚未配置 API Key。请打开设置页面（⚙ 设置）填写 DeepSeek / OpenAI 兼容 Key，"
    "保存后无需重启即可使用对话功能。"
)


class LLMError(RuntimeError):
    """LLM 不可用（无 Key、网络失败、返回异常）。"""


def _settings():
    cfg = get_llm_settings()
    key = (cfg.get("api_key") or "").strip()
    if not key:
        raise LLMError(NO_KEY_MESSAGE)
    base = (cfg.get("base_url") or "").strip()
    model = (cfg.get("model") or "").strip() or "deepseek-v4-pro"
    return key, base, model


def _client(key: str, base: str):
    from openai import OpenAI

    # max_retries=0：SDK 默认超时会自动重试 2 次，一次改路线能被拖到 7 分钟；
    # 这里改成不重试，超时就直接告诉用户，体验更可控。
    if base:
        return OpenAI(api_key=key, base_url=base, max_retries=0, timeout=240)
    return OpenAI(api_key=key, max_retries=0, timeout=240)


def _is_deepseek(model: str, base: str) -> bool:
    model, base = (model or "").lower(), (base or "").lower()
    return "deepseek" in model or "deepseek.com" in base


def chat(
    system: str,
    user: str,
    *,
    json_mode: bool = False,
    temperature: float = 0.25,
    max_tokens: int | None = None,
    timeout: int = 180,
    extra_body: dict | None = None,
    model: str | None = None,
) -> str:
    """一次非流式对话，返回纯文本（json_mode 时返回 JSON 文本）。"""
    key, base, default_model = _settings()
    model = model or default_model
    client = _client(key, base)
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    kwargs: Dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "timeout": timeout,
    }
    if max_tokens:
        kwargs["max_tokens"] = max_tokens
    if extra_body:
        kwargs["extra_body"] = extra_body

    if not _is_deepseek(model, base):
        # 非 DeepSeek 端点优先走 Responses API 之外的兼容路径：
        # 仍然用 chat.completions（绝大多数 OpenAI 兼容代理都支持）。
        pass

    if json_mode:
        try:
            resp = client.chat.completions.create(
                **kwargs, response_format={"type": "json_object"}
            )
            return resp.choices[0].message.content or "{}"
        except Exception:
            resp = client.chat.completions.create(**kwargs)
            return resp.choices[0].message.content or "{}"

    try:
        resp = client.chat.completions.create(**kwargs)
    except Exception as exc:  # 网络 / 鉴权 / 超时
        raise LLMError(f"模型调用失败：{exc}") from exc
    return resp.choices[0].message.content or ""


def chat_json(
    system: str,
    user: str,
    *,
    temperature: float = 0.1,
    timeout: int = 240,
    max_tokens: int | None = None,
    extra_body: dict | None = None,
    model: str | None = None,
) -> Dict[str, Any]:
    """要求模型返回单个 JSON 对象；解析失败抛 LLMError。"""
    raw = chat(
        system,
        user,
        json_mode=True,
        temperature=temperature,
        timeout=timeout,
        max_tokens=max_tokens,
        extra_body=extra_body,
        model=model,
    )
    return parse_json_object(raw)


def parse_json_object(text: str) -> Dict[str, Any]:
    stripped = (text or "").strip()
    stripped = re.sub(r"^```(?:json)?", "", stripped).strip()
    stripped = re.sub(r"```$", "", stripped).strip()
    try:
        data = json.loads(stripped)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", stripped, flags=re.DOTALL)
    if not match:
        raise LLMError("模型没有返回可解析的 JSON。")
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise LLMError(f"模型返回的 JSON 无法解析：{exc}") from exc
    if not isinstance(data, dict):
        raise LLMError("模型返回的 JSON 不是对象。")
    return data
