from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from .api.routes import router
from .core.config import settings
from .monitoring.middleware import MetricsMiddleware
from .monitoring.prometheus import MODEL_INFO
from .monitoring.store import MetricsStore
from .services.model_service import ModelRegistry

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    registry = ModelRegistry(settings.artifacts_dir)
    registry.load_all()
    for m in registry.models.values():
        MODEL_INFO.labels(m.name, m.meta["version"]).set(1)
    app.state.registry = registry
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="XGBoost Inference API", version="1.0.0", lifespan=lifespan)
    app.state.metrics = MetricsStore(settings.latency_window, settings.drift_window)
    app.add_middleware(MetricsMiddleware)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])
    app.include_router(router)

    @app.get("/metrics", include_in_schema=False)
    def prometheus_metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app


app = create_app()
