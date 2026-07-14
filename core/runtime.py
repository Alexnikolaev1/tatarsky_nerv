"""
core/runtime.py
Окружение для локального и облачного (Railway) запуска.

Переменные:
  NERV_HOME          — корень данных (по умолчанию /data на Railway)
  DATA_DIR / OUTPUT_DIR / LOG_DIR — явные пути
  PORT / HOST        — HTTP
  BOARD_USER / BOARD_PASSWORD — Basic Auth (обязателен пароль в cloud)
  BOARD_TOKEN        — альтернатива: Bearer / X-Board-Token
  ALLOW_INSECURE     — 1: разрешить доску без пароля на 0.0.0.0
  SCHEDULE_INLINE    — 1: фоновый scheduler внутри web-процесса
  NERV_ENV / RAILWAY_ENVIRONMENT — детект production
"""
from __future__ import annotations

import base64
import hmac
import logging
import os
import secrets
from typing import Optional, Tuple

logger = logging.getLogger("tatarsky_nerv")


def is_cloud() -> bool:
    if os.environ.get("NERV_ENV", "").lower() in ("production", "prod", "railway"):
        return True
    return bool(os.environ.get("RAILWAY_ENVIRONMENT") or os.environ.get("RAILWAY_PROJECT_ID"))


def nerv_home() -> Optional[str]:
    home = os.environ.get("NERV_HOME", "").strip()
    if home:
        return home
    if is_cloud() and os.path.isdir("/data"):
        return "/data"
    return None


def apply_runtime_paths(cfg_raw: dict) -> dict:
    """Перекрывает general.* путями из env / NERV_HOME. Создаёт каталоги."""
    general = cfg_raw.setdefault("general", {})
    home = nerv_home()
    # Volume/cloud: всегда складываем артефакты в persistent home
    if home:
        general["data_dir"] = os.path.join(home, "data")
        general["output_dir"] = os.path.join(home, "output")
        general["log_dir"] = os.path.join(home, "logs")

    for key, env_key in (
        ("data_dir", "DATA_DIR"),
        ("output_dir", "OUTPUT_DIR"),
        ("log_dir", "LOG_DIR"),
    ):
        val = os.environ.get(env_key, "").strip()
        if val:
            general[key] = val

    for key in ("data_dir", "output_dir", "log_dir"):
        path = general.get(key)
        if path:
            os.makedirs(path, exist_ok=True)
    return cfg_raw


def board_bind() -> Tuple[str, int]:
    """HOST + PORT с уважением к Railway ($PORT)."""
    port_raw = os.environ.get("PORT", "").strip()
    port = int(port_raw) if port_raw else 8787
    default_host = "0.0.0.0" if (port_raw or is_cloud()) else "127.0.0.1"
    host = os.environ.get("HOST", default_host).strip() or default_host
    return host, port


def board_credentials() -> Tuple[str, str, str]:
    """(user, password, token)."""
    user = os.environ.get("BOARD_USER", "editor").strip() or "editor"
    password = os.environ.get("BOARD_PASSWORD", "").strip()
    token = os.environ.get("BOARD_TOKEN", "").strip()
    return user, password, token


def auth_required(host: str) -> bool:
    if os.environ.get("ALLOW_INSECURE", "").strip() in ("1", "true", "yes"):
        return False
    _, password, token = board_credentials()
    if password or token:
        return True
    # публичный bind без секретов — нельзя в cloud
    if is_cloud() or host in ("0.0.0.0", "::", "[::]"):
        return True
    return False


def ensure_board_security(host: str) -> None:
    if not auth_required(host):
        return
    _, password, token = board_credentials()
    if password or token:
        return
    raise SystemExit(
        "Публичная доска без BOARD_PASSWORD или BOARD_TOKEN запрещена. "
        "Задайте секрет в Railway Variables или ALLOW_INSECURE=1 только для отладки."
    )


def check_authorization(authorization_header: str, token_header: str = "") -> bool:
    """True если доступ разрешён."""
    user, password, token = board_credentials()
    if not password and not token:
        return True

    # Bearer / сырой токен
    if token:
        if token_header and hmac.compare_digest(token_header.strip(), token):
            return True
        if authorization_header.lower().startswith("bearer "):
            got = authorization_header[7:].strip()
            if hmac.compare_digest(got, token):
                return True

    if password and authorization_header.lower().startswith("basic "):
        try:
            raw = base64.b64decode(authorization_header[6:].strip()).decode("utf-8")
        except Exception:
            return False
        if ":" not in raw:
            return False
        got_user, got_pass = raw.split(":", 1)
        return hmac.compare_digest(got_user, user) and hmac.compare_digest(got_pass, password)

    return False


def www_authenticate_header() -> str:
    realm = os.environ.get("BOARD_REALM", "Tatarsky Nerv Editor").replace('"', "")
    return f'Basic realm="{realm}"'


def maybe_start_inline_scheduler(config_path: str) -> None:
    """Фоновый scheduler внутри web (один сервис на Railway)."""
    flag = os.environ.get("SCHEDULE_INLINE", "").strip().lower()
    if flag not in ("1", "true", "yes"):
        return
    import threading

    def _loop():
        from scheduler import loop_schedule

        poll = int(os.environ.get("SCHEDULE_POLL", "60"))
        logger.info("Inline scheduler: poll=%ss", poll)
        # включим schedule в runtime, даже если yaml выключен
        try:
            loop_schedule(config_path, poll_seconds=poll)
        except Exception:
            logger.exception("Inline scheduler crashed")

    # гарантируем enabled через env-оверлей файла — делаем в load
    threading.Thread(target=_loop, name="nerv-scheduler", daemon=True).start()


def enable_schedule_from_env(cfg_raw: dict) -> None:
    inline = os.environ.get("SCHEDULE_INLINE", "").strip().lower() in ("1", "true", "yes")
    enabled = os.environ.get("SCHEDULE_ENABLED", "").strip().lower() in ("1", "true", "yes")
    if inline or enabled:
        sched = cfg_raw.setdefault("schedule", {})
        sched["enabled"] = True
    times = os.environ.get("SCHEDULE_TIMES", "").strip()
    if times:
        sched = cfg_raw.setdefault("schedule", {})
        sched["times"] = [t.strip() for t in times.split(",") if t.strip()]


def health_payload(cfg_raw: Optional[dict] = None) -> dict:
    general = (cfg_raw or {}).get("general") or {}
    return {
        "ok": True,
        "service": "tatarsky-nerv",
        "cloud": is_cloud(),
        "data_dir": general.get("data_dir"),
        "output_dir": general.get("output_dir"),
        "revision": os.environ.get("RAILWAY_GIT_COMMIT_SHA")
        or os.environ.get("RAILWAY_DEPLOYMENT_ID")
        or "local",
    }


def safe_compare(a: str, b: str) -> bool:
    return hmac.compare_digest(a, b) if a and b else False


def generate_dev_hint() -> str:
    return secrets.token_urlsafe(12)
