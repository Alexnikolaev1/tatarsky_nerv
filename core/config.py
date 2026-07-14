"""
core/config.py
Типизированная загрузка и валидация конфигурации.

Любая ошибка в YAML (отсутствие ключей, неверные типы) ловится здесь —
оркестратор получает уже проверенный словарь, а не «сырой» yaml.safe_load.
"""
from __future__ import annotations

import copy
import logging
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import yaml

logger = logging.getLogger("tatarsky_nerv")

_REQUIRED_GENERAL = ("newspaper_name", "freshness_hours", "output_dir", "data_dir", "log_dir")


@dataclass
class PipelineOptions:
    """Опции одного запуска — CLI перекрывает значения из YAML."""
    dry_run: bool = False
    skip_publish: bool = False
    skip_audio: bool = False
    skip_cards: bool = False
    skip_charts: bool = False
    max_workers: int = 6
    only_sources: Optional[List[str]] = None  # фильтр по имени источника


@dataclass
class AppConfig:
    raw: Dict[str, Any]
    options: PipelineOptions = field(default_factory=PipelineOptions)

    @property
    def general(self) -> Dict[str, Any]:
        return self.raw["general"]

    @property
    def categories(self) -> Dict[str, List[str]]:
        return self.raw.get("categories", {})

    @property
    def geo(self) -> Dict[str, Any]:
        return self.raw["geo"]

    @property
    def credentials(self) -> Dict[str, Any]:
        return self.raw.get("credentials", {})

    @property
    def pipeline(self) -> Dict[str, Any]:
        return self.raw.get("pipeline", {})

    def official_sources(self) -> List[dict]:
        return enabled_sources(self.raw.get("official_sources", []))

    def telegram_sources(self) -> List[dict]:
        return enabled_sources(
            [s for s in self.raw.get("social_sources", []) if s.get("type") == "telegram"]
        )

    def social_html_sources(self) -> List[dict]:
        return enabled_sources(
            [s for s in self.raw.get("social_sources", []) if s.get("type") == "html"]
        )

    def vk_sources(self) -> List[dict]:
        return enabled_sources(self.raw.get("vk_sources", []))

    def filter_sources(self, sources: List[dict]) -> List[dict]:
        names = self.options.only_sources
        if not names:
            return sources
        lowered = {n.lower() for n in names}
        return [s for s in sources if s.get("name", "").lower() in lowered]


def _deep_merge(base: dict, overlay: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


_DEFAULTS: Dict[str, Any] = {
    "general": {
        "timezone": "Asia/Novosibirsk",
        "duplicate_similarity_threshold": 0.88,
        "log_level": "INFO",
        "cluster_similarity_threshold": 0.72,
        "max_collect_workers": 6,
    },
    "pipeline": {
        "enable_clustering": True,
        "enable_ranking": True,
        "write_run_report": True,
        "allow_synthetic": False,
        "quarantine_needs_review": True,
        "max_unverified_in_issue": 3,
        "require_min_official": 0,
        "skip_placeholder_hosts": True,
        "verify_against_history_days": 7,
        "confirmation_similarity": 0.65,
        "cluster_confirm_similarity": 0.78,
        "silent_source_hours": 36,
    },
    "llm": {"enabled": False},
    "digest": {"enabled": False},
    "schedule": {"enabled": False, "times": ["07:30"], "window_minutes": 8},
    "kill_list": {"sources": [], "urls": []},
    "credentials": {
        "telegram_api_id_env": "TG_API_ID",
        "telegram_api_hash_env": "TG_API_HASH",
        "telegram_session_name": "tatarsky_nerv_session",
        "vk_token_env": "VK_TOKEN",
    },
}


def _is_placeholder_url(url: str) -> bool:
    u = (url or "").lower()
    return "example." in u or "localhost" in u or u.endswith(".test")


def validate_config(cfg: dict) -> None:
    if not isinstance(cfg, dict):
        raise ValueError("Конфиг должен быть словарём YAML")
    if "general" not in cfg:
        raise ValueError("Отсутствует секция 'general'")
    for key in _REQUIRED_GENERAL:
        if key not in cfg["general"]:
            raise ValueError(f"general.{key} обязателен")
    if "geo" not in cfg or "weights_file" not in cfg["geo"]:
        raise ValueError("Секция geo.weights_file обязательна")
    if not isinstance(cfg.get("categories", {}), dict):
        raise ValueError("categories должен быть словарём рубрика -> [keywords]")

    # Помечаем placeholder-источники — оркестратор их пропустит
    skip = cfg.get("pipeline", {}).get("skip_placeholder_hosts", True)
    if skip:
        for section in ("official_sources", "social_sources", "vk_sources"):
            for src in cfg.get(section, []) or []:
                if _is_placeholder_url(src.get("url", "")):
                    src["enabled"] = False
                    src["_skip_reason"] = "placeholder_host"


def enabled_sources(sources: List[dict]) -> List[dict]:
    """Источники с enabled!=false (по умолчанию включены)."""
    return [s for s in sources if s.get("enabled", True)]


def load_config(path: str = "config/config.yaml") -> AppConfig:
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Конфиг не найден: {path}")
    with open(path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    merged = _deep_merge(_DEFAULTS, raw)
    # Railway / env: пути Volume и schedule
    from core.runtime import apply_runtime_paths, enable_schedule_from_env

    apply_runtime_paths(merged)
    enable_schedule_from_env(merged)
    validate_config(merged)
    options = PipelineOptions(
        max_workers=int(merged["general"].get("max_collect_workers", 6)),
    )
    logger.debug("Конфиг загружен из %s", path)
    return AppConfig(raw=merged, options=options)
