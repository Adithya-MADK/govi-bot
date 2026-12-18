# Govi Bot image: the bot and the daily jobs (training stays on the laptop).
# Built on the laptop and sent to the VM with `docker save | ssh ... docker load` (DEPLOYMENT.md).
FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 tzdata \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /usr/local/bin/uv

ENV TZ=Asia/Colombo \
    PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH=/app/.venv/bin:$PATH

# uid 1000 = azureuser on the VM, so the mounted data/ and models/ stay writable
RUN useradd --uid 1000 --create-home govi
WORKDIR /app

COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY config ./config
COPY alembic ./alembic
COPY alembic.ini ./
RUN uv sync --frozen --no-dev && mkdir -p data models && chown -R govi:govi /app

USER govi
CMD ["govi", "--help"]
