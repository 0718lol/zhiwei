"""HTTP 底座：UA 池、超时、轻量重试、代理透传.

多后端路由的语义由各 channel 自己实现（每个 backend 一个纯函数，
按顺序尝试，拿到可解析数据才算成功）——这里只提供单次请求原语.
"""

from __future__ import annotations

import itertools
import os
import time

import httpx

DESKTOP_UA_POOL: tuple[str, ...] = (
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
    ),
    (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36"
    ),
)
MOBILE_UA_POOL: tuple[str, ...] = (
    (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
        "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
    ),
    (
        "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/127.0.0.0 Mobile Safari/537.36"
    ),
)

DESKTOP_UA = DESKTOP_UA_POOL[0]
MOBILE_UA = MOBILE_UA_POOL[0]

DEFAULT_TIMEOUT = 10.0
DEFAULT_RETRIES = 2
DEFAULT_BACKOFF = 0.25
RETRYABLE_STATUS_CODES = frozenset({429, 502, 503, 504})

_desktop_ua_cycle = itertools.cycle(DESKTOP_UA_POOL)


def next_desktop_ua() -> str:
    """Return the next User-Agent from the desktop UA pool."""
    return next(_desktop_ua_cycle)


def _configured_proxy() -> str | None:
    proxy = os.environ.get("ZHIWEI_PROXY", "").strip()
    return proxy or None


def get(
    url: str,
    *,
    ua: str | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    retries: int = DEFAULT_RETRIES,
    backoff: float = DEFAULT_BACKOFF,
) -> httpx.Response:
    """GET with browser-like headers, ZHIWEI_PROXY support, and lightweight retries."""
    base = {
        "User-Agent": ua if ua is not None else next_desktop_ua(),
        "Accept": "text/html,application/json;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
    }
    if headers:
        base.update(headers)

    client_kwargs: dict[str, object] = {
        "timeout": timeout,
        "follow_redirects": True,
        "trust_env": True,
    }
    proxy = _configured_proxy()
    if proxy:
        client_kwargs["proxy"] = proxy

    attempts = max(1, retries + 1)
    with httpx.Client(**client_kwargs) as client:
        for attempt in range(attempts):
            try:
                resp = client.get(url, headers=base)
            except httpx.TransportError:
                if attempt + 1 >= attempts:
                    raise
                if backoff > 0:
                    time.sleep(backoff * (2**attempt))
                continue

            if resp.status_code in RETRYABLE_STATUS_CODES and attempt + 1 < attempts:
                if backoff > 0:
                    time.sleep(backoff * (2**attempt))
                continue
            return resp

    raise RuntimeError("unreachable")


def get_json(url: str, **kwargs) -> object:
    """GET and parse JSON, raising a readable error on bad payloads."""
    resp = get(url, **kwargs)
    try:
        return resp.json()
    except ValueError as e:
        raise ValueError(f"non-JSON response from {url} (HTTP {resp.status_code}): {e}") from e
