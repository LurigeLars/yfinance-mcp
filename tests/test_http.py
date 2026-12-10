from __future__ import annotations

import logging

import pytest

import yfinance_mcp.http as http_runtime
from yfinance_mcp.http import http_settings


def test_http_defaults_to_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("YFINANCE_MCP_HOST", raising=False)
    monkeypatch.delenv("YFINANCE_MCP_PORT", raising=False)
    monkeypatch.delenv("YFINANCE_MCP_ALLOW_NON_LOOPBACK", raising=False)

    assert http_settings() == ("127.0.0.1", 8772)


def test_non_loopback_requires_explicit_opt_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("YFINANCE_MCP_HOST", "0.0.0.0")
    monkeypatch.delenv("YFINANCE_MCP_ALLOW_NON_LOOPBACK", raising=False)

    with pytest.raises(RuntimeError, match="Non-loopback"):
        http_settings()


def test_non_loopback_can_be_explicitly_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("YFINANCE_MCP_HOST", "0.0.0.0")
    monkeypatch.setenv("YFINANCE_MCP_ALLOW_NON_LOOPBACK", "1")
    monkeypatch.setenv("YFINANCE_MCP_PORT", "9000")

    assert http_settings() == ("0.0.0.0", 9000)


@pytest.mark.parametrize("port", ["0", "65536", "not-a-number"])
def test_invalid_http_port_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
    port: str,
) -> None:
    monkeypatch.setenv("YFINANCE_MCP_PORT", port)

    with pytest.raises(RuntimeError):
        http_settings()


def test_main_uses_fastmcp4_http_path_keyword(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, object]] = []

    def fake_run(**kwargs: object) -> None:
        calls.append(kwargs)

    monkeypatch.delenv("YFINANCE_MCP_HOST", raising=False)
    monkeypatch.delenv("YFINANCE_MCP_PORT", raising=False)
    monkeypatch.setattr(http_runtime.mcp, "run", fake_run)

    http_runtime.main()

    assert calls == [
        {
            "transport": "streamable-http",
            "host": "127.0.0.1",
            "port": 8772,
            "path": "/mcp",
        }
    ]


def test_actual_http_transport_across_protocol_eras(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    from types import SimpleNamespace

    from fastmcp.utilities.tests import asgi_server

    from yfinance_mcp import server

    expected = {"symbol": "TEST", "expirations": ["2027-01-15"]}
    monkeypatch.setattr(
        server, "_service",
        SimpleNamespace(option_expirations=lambda symbol: {**expected, "symbol": symbol}),
    )

    async def run() -> None:
        # Exercise the real Streamable HTTP application without a socket,
        # external market-data requests or credentials.
        async with asgi_server(server.mcp, transport="streamable-http", path="/mcp") as http:
            baseline = None
            for mode in ("auto", "2026-07-28", "legacy"):
                async with http.client(mode=mode) as client:
                    if mode == "legacy":
                        assert client.protocol_version != "2026-07-28"
                    else:
                        assert client.protocol_version == "2026-07-28"
                    names = {tool.name for tool in await client.list_tools()}
                    assert "option_expirations" in names
                    result = await client.call_tool("option_expirations", {"symbol": "TEST"})
                    assert result.data == expected
                    if baseline is None:
                        baseline = names
                    assert names == baseline

    asyncio.run(run())


def _asgi_get(app: object, path: str) -> tuple[int, bytes]:
    import asyncio

    messages: list[dict[str, object]] = []

    async def receive() -> dict[str, object]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, object]) -> None:
        messages.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "GET", "scheme": "http", "path": path, "raw_path": path.encode(),
        "query_string": b"", "root_path": "", "headers": [(b"host", b"test")],
        "client": ("127.0.0.1", 1), "server": ("test", 80),
    }
    asyncio.run(app(scope, receive, send))  # type: ignore[operator]
    status = next(m["status"] for m in messages if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return int(status), body  # type: ignore[arg-type]


def test_health_route_answers_without_session() -> None:
    from yfinance_mcp import server

    app = server.mcp.http_app(transport="streamable-http", path="/mcp")

    assert _asgi_get(app, http_runtime.HEALTH_PATH) == (200, b"ok")


def _access_record(path: str) -> logging.LogRecord:
    return logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 0,
        '%s - "%s %s HTTP/%s" %d', ("127.0.0.1:1", "GET", path, "1.1", 200), None,
    )


def test_access_log_drops_only_health_probes() -> None:
    log_filter = http_runtime._HealthAccessLogFilter()

    assert not log_filter.filter(_access_record("/healthz"))
    assert not log_filter.filter(_access_record("/healthz?probe=1"))
    assert log_filter.filter(_access_record("/mcp"))
    assert log_filter.filter(_access_record("/healthz-other"))


def test_main_installs_health_log_filter_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http_runtime.mcp, "run", lambda **_: None)
    access_logger = logging.getLogger("uvicorn.access")

    http_runtime.main()
    http_runtime.main()

    assert access_logger.filters.count(http_runtime._health_filter) == 1
