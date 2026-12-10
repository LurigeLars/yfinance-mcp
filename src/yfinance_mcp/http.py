from __future__ import annotations

import logging
import os

from starlette.requests import Request
from starlette.responses import PlainTextResponse

from .server import mcp

_DEFAULT_HOST = "127.0.0.1"
_DEFAULT_PORT = 8772
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
HEALTH_PATH = "/healthz"


@mcp.custom_route(HEALTH_PATH, methods=["GET"], include_in_schema=False)
async def healthz(_request: Request) -> PlainTextResponse:
    """Liveness probe: answers without creating an MCP session or reaching Yahoo."""
    return PlainTextResponse("ok")


class _HealthAccessLogFilter(logging.Filter):
    """Drop uvicorn access-log lines for the container health probe only."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3:
            path = str(args[2]).split("?", 1)[0]
            return path != HEALTH_PATH
        return True


_health_filter = _HealthAccessLogFilter()


def _quiet_health_access_log() -> None:
    access_logger = logging.getLogger("uvicorn.access")
    if _health_filter not in access_logger.filters:
        access_logger.addFilter(_health_filter)


def http_settings() -> tuple[str, int]:
    """Resolve and validate the local HTTP bind settings."""
    host = os.environ.get("YFINANCE_MCP_HOST", _DEFAULT_HOST).strip() or _DEFAULT_HOST
    raw_port = os.environ.get("YFINANCE_MCP_PORT", str(_DEFAULT_PORT)).strip()

    try:
        port = int(raw_port)
    except ValueError as exc:
        raise RuntimeError("YFINANCE_MCP_PORT must be an integer") from exc

    if not 1 <= port <= 65535:
        raise RuntimeError("YFINANCE_MCP_PORT must be between 1 and 65535")

    if host not in _LOOPBACK_HOSTS and os.environ.get(
        "YFINANCE_MCP_ALLOW_NON_LOOPBACK"
    ) != "1":
        raise RuntimeError(
            "Non-loopback binding requires YFINANCE_MCP_ALLOW_NON_LOOPBACK=1"
        )

    return host, port


def main() -> None:
    """Run the same read-only MCP server over Streamable HTTP."""
    host, port = http_settings()
    _quiet_health_access_log()
    mcp.run(
        transport="streamable-http",
        host=host,
        port=port,
        path="/mcp",
    )
