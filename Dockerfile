# A API, o agendador e o robô, com o Chromium. Sobe pelo compose.yaml, ao lado do
# PostgreSQL.
FROM python:3.14-slim

# O Chromium e o chromedriver da mesma versão, do Debian. O chromium-l10n traz o
# português: sem ele, os campos de data e hora esperam o formato americano.
RUN apt-get update \
 && apt-get install -y --no-install-recommends chromium chromium-driver chromium-l10n \
 && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.11.20 /uv /bin/uv

WORKDIR /app
# Primeiro só as dependências, que mudam pouco: a camada fica em cache entre os
# builds. O uv usa o Python da imagem.
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY app ./app

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    HEADLESS=true \
    CHROME_BIN=/usr/bin/chromium \
    CHROMEDRIVER=/usr/bin/chromedriver \
    PASTA_EVIDENCIAS=/dados/evidencias \
    PASTA_LOGS=/dados/logs

EXPOSE 8000
CMD ["uvicorn", "app.servidor:criar_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
