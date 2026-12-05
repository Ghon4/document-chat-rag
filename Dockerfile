FROM python:3.12-slim

# uv resolves and installs from uv.lock, so the image gets the same versions as a local `uv sync`.
RUN pip install --no-cache-dir uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Dependencies first: this layer is rebuilt only when pyproject.toml or uv.lock change.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

# Then the project itself. pyproject.toml names README.md as the readme, so the build needs it.
COPY README.md ./
COPY src ./src
RUN uv sync --locked --no-dev

# AWS Lambda Web Adapter: lets the same image run unchanged on Lambda behind a function URL.
# Outside Lambda the extension is inert, so `docker run` and compose behave as before.
COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:0.9.1 /lambda-adapter /opt/extensions/lambda-adapter
ENV AWS_LWA_PORT=8000 \
    AWS_LWA_READINESS_CHECK_PATH=/docs

RUN useradd --create-home --uid 1000 app
USER app

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/docs', timeout=3)"]

# Settings (LLM_API_KEY, DATABASE_URL, ...) arrive as environment variables; see docker-compose.yml.
CMD ["uvicorn", "python_ai.main:app", "--host", "0.0.0.0", "--port", "8000"]
