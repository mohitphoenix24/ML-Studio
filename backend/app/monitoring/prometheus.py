"""Prometheus instruments. Scrape GET /metrics."""
from prometheus_client import Counter, Gauge, Histogram

BUCKETS = (0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5)

HTTP_REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram("http_request_duration_seconds", "HTTP request latency", ["route"], buckets=BUCKETS)
MODEL_LATENCY = Histogram("model_inference_duration_seconds", "Model-only inference latency", ["model"], buckets=BUCKETS)
PREDICTIONS = Counter("predictions_total", "Rows predicted", ["model"])
MODEL_INFO = Gauge("model_info", "Loaded model version", ["model", "version"])
