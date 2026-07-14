"""Сборщики новостей. Реестр: collectors.base.COLLECTORS."""
from collectors.base import collect_all_parallel, ensure_collectors_loaded, register

__all__ = ["collect_all_parallel", "ensure_collectors_loaded", "register"]
