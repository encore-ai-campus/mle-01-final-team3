# 백엔드·Agent 접수 서버·워커 이미지. docker/compose.yaml의 target으로 고른다.
FROM python:3.12-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /usr/local/bin/uv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 UV_NO_CACHE=1
RUN useradd --uid 1000 --create-home app \
    && mkdir -p /app/tmp/retrieval \
    && chown -R app:app /app
WORKDIR /app
COPY --chmod=755 docker/entrypoint.sh /usr/local/bin/entrypoint.sh
ENTRYPOINT ["entrypoint.sh"]

FROM base AS backend
COPY docker/requirements-backend.txt /tmp/requirements.txt
RUN uv pip install --system -r /tmp/requirements.txt
COPY src/backend /app/src/backend
# 사내 규칙 초안을 외부로 보내기 전에 개인정보를 가릴 때 읽는다 (app/library/drafting.py)
COPY src/guardrail/external_mask.py /app/src/guardrail/external_mask.py
WORKDIR /app/src/backend
USER app
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM base AS agent
COPY docker/requirements-agent.txt /tmp/requirements.txt
RUN uv pip install --system -r /tmp/requirements.txt
COPY src /app/src
USER app
CMD ["uvicorn", "src.supervisor.main:create_app_from_env", "--factory", "--host", "0.0.0.0", "--port", "9000", "--env-file", "/app/.env"]

FROM base AS worker
COPY docker/requirements-worker.txt /tmp/requirements.txt
# GPU용 torch(수 GB) 대신 CPU용을 받는다
RUN uv pip install --system --torch-backend cpu -r /tmp/requirements.txt
COPY src /app/src
ENV HF_HUB_OFFLINE=1
USER app
CMD ["python", "-m", "src.supervisor.queue_worker", "--search", "live"]
