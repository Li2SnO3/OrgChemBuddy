# -*- coding: utf-8 -*-
"""设置页后端：只保留 API Key / 接口 / 模型配置。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter
from pydantic import BaseModel

import config_store as cfg

router = APIRouter(prefix="/api", tags=["settings"])


class SettingsUpdate(BaseModel):
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    model: Optional[str] = None


def _settings_payload() -> Dict[str, Any]:
    config = cfg.load_config()
    llm_cfg = config.get("llm") or {}
    return {
        "llm": {
            "base_url": llm_cfg.get("base_url") or "",
            "model": llm_cfg.get("model") or "",
            "api_key_set": bool((llm_cfg.get("api_key") or "").strip()),
            "api_key_masked": cfg.mask_api_key(llm_cfg.get("api_key") or ""),
        },
        "knowledge_base": {
            "active_dataset": "",
            "active_name": "机理图库",
            "active_unique_templates": 0,
            "active_chapters": 0,
            "is_default": True,
        },
        "defaults": {
            "base_url": cfg.DEFAULT_CONFIG["llm"]["base_url"],
            "model": cfg.DEFAULT_CONFIG["llm"]["model"],
            "default_library": "",
        },
        "lab_profile": {},
        "version": "3.1.0",
        "server_time": datetime.now().isoformat(timespec="seconds"),
    }


@router.get("/settings")
def get_settings() -> Dict[str, Any]:
    return _settings_payload()


@router.post("/settings")
def update_settings(body: SettingsUpdate) -> Dict[str, Any]:
    config = cfg.load_config()
    llm_cfg = config.setdefault("llm", {})

    if body.api_key is not None:
        value = body.api_key.strip()
        if value == "__CLEAR__":
            llm_cfg["api_key"] = ""
        elif value:
            llm_cfg["api_key"] = value
    if body.base_url is not None:
        llm_cfg["base_url"] = body.base_url.strip()
    if body.model is not None:
        llm_cfg["model"] = body.model.strip()

    cfg.save_config(config)
    return {"ok": True, "settings": _settings_payload()}


@router.post("/settings/test")
def test_llm() -> Dict[str, Any]:
    llm = cfg.get_llm_settings()
    if not llm.get("api_key"):
        return {"ok": False, "message": "尚未填写 API Key"}
    try:
        from openai import OpenAI

        kwargs: Dict[str, Any] = {"api_key": llm["api_key"], "timeout": 20}
        if llm.get("base_url"):
            kwargs["base_url"] = llm["base_url"]
        client = OpenAI(**kwargs)
        started = datetime.now()
        resp = client.chat.completions.create(
            model=llm.get("model") or "deepseek-chat",
            messages=[{"role": "user", "content": "请只回复：OK"}],
            temperature=0,
            max_tokens=256,
        )
        latency = int((datetime.now() - started).total_seconds() * 1000)
        reply = (resp.choices[0].message.content or "").strip()[:60]
        return {"ok": True, "latency_ms": latency, "model": llm.get("model"), "reply": reply}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": str(exc)[:400]}
