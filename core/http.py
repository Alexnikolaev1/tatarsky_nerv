"""
core/http.py
Единый HTTP-клиент с ретраями и уважительным User-Agent.

Все коллекторы официальных сайтов ходят через него — единая политика
таймаутов, повторных попыток и заголовков вместо копипасты requests.get.
"""
from __future__ import annotations

import logging
import time
from typing import Optional

import requests
from requests.adapters import HTTPAdapter

logger = logging.getLogger("tatarsky_nerv")

DEFAULT_HEADERS = {
    "User-Agent": (
        "TatarskyNerv/2.0 (+local-news-monitoring; "
        "contact: editor@tatarskaya-pravda.example)"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.5",
}


class ResilientSession:
    """Обёртка над requests.Session с экспоненциальными ретраями."""

    def __init__(
        self,
        timeout: float = 15.0,
        max_retries: int = 3,
        backoff: float = 0.8,
        headers: Optional[dict] = None,
    ):
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff = backoff
        self.session = requests.Session()
        self.session.headers.update(headers or DEFAULT_HEADERS)
        # urllib3 Retry работает только для некоторых статус-кодов;
        # сетевые сбои и 5xx мы всё равно ловим вручную ниже.
        adapter = HTTPAdapter(pool_connections=10, pool_maxsize=20)
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)

    def get(self, url: str, **kwargs) -> requests.Response:
        kwargs.setdefault("timeout", self.timeout)
        verify = kwargs.pop("verify", True)
        last_exc: Optional[Exception] = None
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(url, verify=verify, **kwargs)
                if resp.status_code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                    sleep_for = self.backoff * (2 ** (attempt - 1))
                    logger.debug(
                        "HTTP %s для %s — повтор через %.1fs (попытка %d/%d)",
                        resp.status_code, url, sleep_for, attempt, self.max_retries,
                    )
                    time.sleep(sleep_for)
                    continue
                resp.raise_for_status()
                return resp
            except requests.exceptions.SSLError as exc:
                # госпорталы иногда с битой цепочкой — один мягкий retry
                if verify and attempt == 1:
                    logger.warning("SSL ошибка %s — повтор без verify", url)
                    verify = False
                    last_exc = exc
                    continue
                last_exc = exc
                break
            except requests.RequestException as exc:
                last_exc = exc
                if attempt >= self.max_retries:
                    break
                sleep_for = self.backoff * (2 ** (attempt - 1))
                logger.debug(
                    "Сетевая ошибка %s — повтор через %.1fs (попытка %d/%d)",
                    exc, sleep_for, attempt, self.max_retries,
                )
                time.sleep(sleep_for)
        assert last_exc is not None
        raise last_exc

    def close(self) -> None:
        self.session.close()


_SHARED: Optional[ResilientSession] = None


def get_http() -> ResilientSession:
    global _SHARED
    if _SHARED is None:
        _SHARED = ResilientSession()
    return _SHARED
