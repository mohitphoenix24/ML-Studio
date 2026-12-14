# Backend image (FastAPI serving XGBoost and scikit-learn models). Build from the project root:
#   docker build -t xgb-api .
# Runs unchanged as a normal container (docker compose / CI) and as an AWS Lambda container image: the Lambda Web
# Adapter below turns Lambda invocations into plain HTTP requests to uvicorn. Outside Lambda it does nothing.
FROM python:3.11-slim

# AWS Lambda Web Adapter (pinned). It starts as a Lambda extension, waits for /api/health to answer (= models loaded),
# then forwards each request to the app on AWS_LWA_PORT.
COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:0.9.1 /lambda-adapter /opt/extensions/lambda-adapter
ENV AWS_LWA_PORT=8000 AWS_LWA_READINESS_CHECK_PATH=/api/health AWS_LWA_ASYNC_INIT=true

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DEFAULT_TIMEOUT=120 PIP_RETRIES=8

# xgboost's wheel needs the OpenMP runtime
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt

# Layout matters: config.py resolves PROJECT_ROOT/models, so keep /app/backend + /app/models
COPY backend/app backend/app
COPY models models

RUN useradd --create-home --uid 10001 appuser && chown -R appuser /app
USER appuser

WORKDIR /app/backend
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=60s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/api/health || exit 1

# One worker on purpose: each Lambda execution environment (or container) handles one request at a time and
# the platform scales by starting more of them.
# --proxy-headers: we sit behind a proxy (Netlify -> Lambda Function URL).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
