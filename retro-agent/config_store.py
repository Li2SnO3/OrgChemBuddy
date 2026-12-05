# -*- coding: utf-8 -*-
"""本地配置存储（API Key / 知识库选择 / 界面选项）。

配置文件（v3.1.0 起）：
  Windows: %LOCALAPPDATA%\\OrgChemBuddy\\settings.json
  其他系统: ~/.config/OrgChemBuddy/settings.json
旧版路径 retro-agent/config/settings.json 仅用于一次迁移，迁移后自动删除，
避免把 API Key 留在程序目录、被打包发给别人。

- 程序启动不需要该文件；缺失时用默认值（API Key 为空）。
- 设置页面写入该文件；agent_runtime / chapter_engine 每次请求时动态读取，
  所以修改 API Key 或切换知识库后**不需要重启服务**。

密钥安全：新路径在用户目录，不在程序文件夹内；分发安装包也不会包含。
"""

from __future__ import annotations

import copy
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent          # Retro-Learn/
AGENT_DIR = REPO_ROOT / "retro-agent"


def _user_config_dir() -> Path:
    """把配置放到程序目录之外，避免打包时把 API Key 带出去。"""
    override = os.environ.get("ORGCHEMBUDDY_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return Path(base) / "OrgChemBuddy"
        return Path.home() / "AppData" / "Local" / "OrgChemBuddy"
    return Path.home() / ".config" / "OrgChemBuddy"


CONFIG_DIR = _user_config_dir()
CONFIG_FILE = CONFIG_DIR / "settings.json"
LEGACY_CONFIG_FILE = AGENT_DIR / "config" / "settings.json"

# 与旧脚本兼容：course_mapping/active_course.json 仍会被同步写入
ACTIVE_COURSE_FILE = REPO_ROOT / "course_mapping" / "active_course.json"

DEFAULT_CHAPTER_LIBRARY = (
    REPO_ROOT / "SimpRetro4Learn" / "chapter_single_step" / "data"
    / "library_1270_chapter_templates.json"
)

DEFAULT_CONFIG: Dict[str, Any] = {
    "schema_version": 1,
    "llm": {
        "api_key": "",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-v4-pro",
    },
    "knowledge_base": {
        # 空字符串 = 使用论文原版章节库（library_1270）
        "active_dataset": "",
    },
    "ui": {
        "language": "zh",
    },
    # 本校实验室档案（教师可在设置页维护；用于实验条件表/安全检测/学时约束）
    "lab_profile": {
        "university": "",
        "course": "",
        "max_hours_per_session": 4,
        "hours_per_step_default": 2.0,
        "solvents_in_stock": ["水", "乙醇", "乙酸乙酯", "石油醚", "二氯甲烷", "丙酮", "乙醚", "甲醇", "四氢呋喃", "N,N-二甲基甲酰胺"],
        "reagents": [
            {"name": "对硝基甲苯", "status": "有", "note": ""},
            {"name": "高锰酸钾", "status": "有", "note": ""},
            {"name": "乙醇", "status": "有", "note": ""},
            {"name": "浓硫酸", "status": "有", "note": ""},
            {"name": "铁粉", "status": "有", "note": ""},
            {"name": "氯化铵", "status": "有", "note": ""},
            {"name": "正丁基锂", "status": "禁用", "note": "无无水无氧条件"},
        ],
        "equipment": [
            {"name": "熔点仪", "available": True, "note": ""},
            {"name": "红外光谱仪", "available": True, "note": ""},
            {"name": "旋转蒸发仪", "available": True, "note": ""},
            {"name": "磁力搅拌器", "available": True, "note": ""},
            {"name": "低温反应浴(-78°C)", "available": False, "note": "暂无"},
            {"name": "臭氧发生器", "available": False, "note": "暂无，需实验中心协调"},
            {"name": "高压氢化釜", "available": False, "note": "需审批"},
            {"name": "无水无氧操作箱/双排管", "available": False, "note": ""},
            {"name": "微波反应器", "available": False, "note": ""},
            {"name": "柱层析装置", "available": True, "note": ""},
        ],
        "notes": "",
    },
}

_lock = threading.Lock()
_cache_lock = threading.Lock()
_cache: Optional[Dict[str, Any]] = None
_cache_mtime: float = 0.0


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def load_config(force: bool = False) -> Dict[str, Any]:
    """读取配置（带 mtime 缓存，外部修改文件后自动刷新）。"""
    global _cache, _cache_mtime
    with _cache_lock:
        source = CONFIG_FILE if CONFIG_FILE.exists() else LEGACY_CONFIG_FILE
        try:
            mtime = source.stat().st_mtime
        except OSError:
            _cache = copy.deepcopy(DEFAULT_CONFIG)
            _cache_mtime = 0.0
            return copy.deepcopy(_cache)
        if _cache is not None and not force and mtime == _cache_mtime:
            return copy.deepcopy(_cache)
        try:
            data = json.loads(source.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        merged = _deep_merge(DEFAULT_CONFIG, data)
        # 旧版 settings.json 在程序目录：首次读取时迁移到用户目录并删除旧文件，
        # 之后无论怎么打包程序文件夹都不会带 API Key。
        if source == LEGACY_CONFIG_FILE and not CONFIG_FILE.exists():
            try:
                CONFIG_DIR.mkdir(parents=True, exist_ok=True)
                CONFIG_FILE.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
                source.unlink()
                mtime = CONFIG_FILE.stat().st_mtime
            except Exception:
                pass
        elif source == CONFIG_FILE and LEGACY_CONFIG_FILE.exists():
            try:
                LEGACY_CONFIG_FILE.unlink()
            except Exception:
                pass
        _cache = merged
        _cache_mtime = mtime
        return copy.deepcopy(merged)


def save_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """保存配置（自动补默认字段），返回实际写入的配置。"""
    global _cache, _cache_mtime
    merged = _deep_merge(DEFAULT_CONFIG, config or {})
    with _lock:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(CONFIG_FILE)
        # 迁移完成后删除程序目录里的旧 settings.json
        try:
            if LEGACY_CONFIG_FILE.exists():
                LEGACY_CONFIG_FILE.unlink()
        except Exception:
            pass
    with _cache_lock:
        _cache = merged
        try:
            _cache_mtime = CONFIG_FILE.stat().st_mtime
        except OSError:
            _cache_mtime = 0.0
    return copy.deepcopy(merged)


def resolve_path(value: str) -> Optional[Path]:
    """把配置里的相对路径解析成绝对路径（相对 Retro-Learn 根目录）。"""
    value = (value or "").strip()
    if not value:
        return None
    path = Path(value)
    if not path.is_absolute():
        path = REPO_ROOT / path
    try:
        return path.resolve()
    except OSError:
        return path


def to_config_path(path: Path) -> str:
    """尽量存成相对 Retro-Learn 根目录的路径，便于整个目录搬移后仍然有效。"""
    path = Path(path)
    try:
        resolved = path.resolve()
        return resolved.relative_to(REPO_ROOT).as_posix()
    except (OSError, ValueError):
        return str(path)


def get_llm_settings() -> Dict[str, str]:
    """LLM 配置。环境变量优先（便于临时覆盖），否则用配置文件。"""
    cfg = load_config().get("llm") or {}
    api_key = os.environ.get("OPENAI_API_KEY") or cfg.get("api_key") or ""
    base_url = os.environ.get("OPENAI_BASE_URL") or cfg.get("base_url") or ""
    model = os.environ.get("OPENAI_MODEL") or cfg.get("model") or ""
    return {
        "api_key": api_key.strip(),
        "base_url": base_url.strip(),
        "model": model.strip() or "deepseek-v4-pro",
    }


def get_lab_profile() -> Dict[str, Any]:
    """本校实验室档案：试剂、仪器、溶剂、单次实验学时上限等。"""
    profile = load_config().get("lab_profile") or {}
    merged = copy.deepcopy(DEFAULT_CONFIG["lab_profile"])
    for key, value in profile.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = {**merged[key], **value}
        else:
            merged[key] = value
    return merged


def save_lab_profile(profile: Dict[str, Any]) -> Dict[str, Any]:
    """保存实验室档案（合并进 settings.json）。"""
    config = load_config()
    config["lab_profile"] = profile or {}
    saved = save_config(config)
    return saved.get("lab_profile") or {}


def get_active_dataset() -> Path:
    """当前生效的章节模板库。优先级：配置文件 > 环境变量 > 论文原版库。"""
    cfg = load_config().get("knowledge_base") or {}
    configured = resolve_path(cfg.get("active_dataset", ""))
    if configured and configured.exists():
        return configured

    # 兼容旧版：course_mapping/active_course.json
    if ACTIVE_COURSE_FILE.exists():
        try:
            legacy = json.loads(ACTIVE_COURSE_FILE.read_text(encoding="utf-8-sig"))
            legacy_path = resolve_path(legacy.get("dataset", ""))
            if legacy_path and legacy_path.exists():
                return legacy_path
        except Exception:
            pass

    env_path = os.environ.get("RETRO_CHAPTER_DATASET")
    if env_path:
        env_path = Path(env_path)
        if env_path.exists():
            return env_path

    return DEFAULT_CHAPTER_LIBRARY


def set_active_dataset(dataset: Optional[str]) -> Optional[str]:
    """设置当前知识库（传空 = 恢复论文原版），返回保存后的配置值。"""
    cfg = load_config()
    value = (dataset or "").strip()
    cfg.setdefault("knowledge_base", {})["active_dataset"] = value
    saved = save_config(cfg)

    # 同步旧脚本用的 active_course.json（兼容 apply/reset 脚本与 server-hidden）
    payload = {
        "dataset": str(resolve_path(value)) if value else str(DEFAULT_CHAPTER_LIBRARY),
        "profile": "",
        "ui_patched": False,
        "applied_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "source": "settings_page",
    }
    try:
        ACTIVE_COURSE_FILE.parent.mkdir(parents=True, exist_ok=True)
        if value:
            ACTIVE_COURSE_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        elif ACTIVE_COURSE_FILE.exists():
            ACTIVE_COURSE_FILE.unlink()
    except OSError:
        pass

    return saved.get("knowledge_base", {}).get("active_dataset", "")


def mask_api_key(key: str) -> str:
    key = (key or "").strip()
    if not key:
        return ""
    if len(key) <= 10:
        return key[:2] + "***"
    return f"{key[:6]}...{key[-4:]}"
