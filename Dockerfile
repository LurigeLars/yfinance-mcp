FROM python:3.14.11-slim-trixie@sha256:4f5e968fa5626f4e8cd05b669f930d985d25643c98017d71e4a013f42c5debe0 AS python

FROM ghcr.io/astral-sh/uv:0.12.17@sha256:10787c682e4184e4f290de1171fd4703dc63de99221f10fe1c99002ce7fa9acc AS uv

FROM python AS build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never
COPY LICENSE README.md pyproject.toml uv.lock ./
COPY src/ src/
RUN uv sync --locked --no-dev --no-editable --no-cache

FROM python AS runtime
WORKDIR /app
ENV HOME=/tmp \
    LOCALAPPDATA=/var/lib/yfinance-mcp \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
# The runtime needs only the locked virtualenv, including for entry points.
RUN python -m pip uninstall --yes pip \
    && rm -rf /usr/local/lib/python3.14/ensurepip \
    && install -d -m 0700 -o 10001 -g 10001 "$LOCALAPPDATA" "$LOCALAPPDATA/yfinance-mcp"
COPY --from=build /app/.venv /app/.venv
USER 10001:10001
EXPOSE 8772
CMD ["/app/.venv/bin/yfinance-mcp-http"]
