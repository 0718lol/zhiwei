"""HTTP 底座回归：ZHIWEI_PROXY 透传、轻量重试与 UA 池."""

from __future__ import annotations

import httpx
import pytest

from zhiwei import http as zhttp


def test_zhiwei_proxy_forwarded_to_httpx_client(monkeypatch):
    captured: dict[str, object] = {}

    class DummyClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, headers=None):
            return httpx.Response(200, text="ok", request=httpx.Request("GET", url))

    monkeypatch.setenv("ZHIWEI_PROXY", "http://127.0.0.1:7890")
    monkeypatch.setattr(zhttp.httpx, "Client", DummyClient)

    resp = zhttp.get("https://example.com", backoff=0)
    assert resp.status_code == 200
    assert captured["proxy"] == "http://127.0.0.1:7890"


def test_retries_transient_transport_and_5xx_errors(monkeypatch):
    calls = {"n": 0}

    class FlakyClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, headers=None):
            calls["n"] += 1
            req = httpx.Request("GET", url)
            if calls["n"] == 1:
                raise httpx.ConnectTimeout("timeout", request=req)
            if calls["n"] == 2:
                return httpx.Response(503, text="busy", request=req)
            return httpx.Response(200, json={"ok": True}, request=req)

    monkeypatch.delenv("ZHIWEI_PROXY", raising=False)
    monkeypatch.setattr(zhttp.httpx, "Client", FlakyClient)

    data = zhttp.get_json("https://example.com/api", retries=2, backoff=0)
    assert data == {"ok": True}
    assert calls["n"] == 3


def test_does_not_retry_non_retryable_4xx(monkeypatch):
    calls = {"n": 0}

    class NotFoundClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, headers=None):
            calls["n"] += 1
            return httpx.Response(404, text="missing", request=httpx.Request("GET", url))

    monkeypatch.setattr(zhttp.httpx, "Client", NotFoundClient)
    resp = zhttp.get("https://example.com/missing", retries=2, backoff=0)
    assert resp.status_code == 404
    assert calls["n"] == 1


def test_raises_transport_error_after_exhausting_retries(monkeypatch):
    class DeadClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, headers=None):
            raise httpx.ConnectError("down", request=httpx.Request("GET", url))

    monkeypatch.setattr(zhttp.httpx, "Client", DeadClient)
    with pytest.raises(httpx.ConnectError):
        zhttp.get("https://example.com", retries=1, backoff=0)
