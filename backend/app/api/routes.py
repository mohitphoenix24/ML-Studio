from __future__ import annotations

import time

import numpy as np
from fastapi import APIRouter, HTTPException, Query, Request

from ..core.config import settings
from ..monitoring.prometheus import MODEL_LATENCY, PREDICTIONS
from ..schemas import BatchPredictRequest, BatchPredictResponse, PredictRequest, PredictResponse
from ..services.model_service import InvalidInput, LoadedModel, ModelNotFound

router = APIRouter(prefix="/api")


def _model(request: Request, name: str) -> LoadedModel:
    try:
        return request.app.state.registry.get(name)
    except ModelNotFound:
        raise HTTPException(404, f"model '{name}' not found. Available: {list(request.app.state.registry.models)}")


def _range_warnings(m: LoadedModel, features: dict[str, float]) -> list[str]:
    """Flag inputs outside the training range: XGBoost can't extrapolate, so predictions there are unreliable."""
    out = []
    for f in m.meta["features"]:
        v = features.get(f["name"])
        if v is not None and (v < f["min"] or v > f["max"]):
            out.append(f"{f['name']}={v:g} is outside the training range [{f['min']:g}, {f['max']:g}]")
    return out


def _run(request: Request, m: LoadedModel, rows: list[dict[str, float]], explain: bool):
    try:
        results, ms = m.predict(rows, explain=explain)
    except InvalidInput as e:
        raise HTTPException(422, str(e))
    request.state.metrics_ctx = {"model_ms": ms, "model": m.name}
    MODEL_LATENCY.labels(m.name).observe(ms / 1000)
    PREDICTIONS.labels(m.name).inc(len(rows))
    arr = np.array([[r[f] for f in m.feature_names] for r in rows], dtype=float)
    outs = np.array([r["prediction"] if m.task == "regression" else r["probabilities"][m.meta["target"]["class_names"][1]]
                     for r in results], dtype=float)
    request.app.state.metrics.record_prediction(m.name, arr, outs)
    return results, ms


@router.get("/health")
async def health(request: Request):
    # async + O(1): runs on the event loop, not the threadpool that sync predict calls share. Under load
    # (e.g. the UI's 10k-request test) a sync health check queued behind predictions, exceeded the ECS
    # health-check timeout, and ECS killed a container that was only busy, not broken.
    reg = request.app.state.registry
    return {"status": "ok" if reg.models else "no_models", "models": list(reg.models),
            "uptime_s": time.time() - request.app.state.metrics.started_at}


@router.get("/models")
def list_models(request: Request):
    return [{"name": m.name, "title": m.meta["title"], "task": m.task, "version": m.meta["version"],
             "n_features": len(m.feature_names), "description": m.meta["description"]}
            for m in request.app.state.registry.models.values()]


@router.get("/models/{name}")
def model_detail(name: str, request: Request):
    return _model(request, name).meta


@router.post("/models/{name}/predict", response_model=PredictResponse)
def predict(name: str, body: PredictRequest, request: Request):
    m = _model(request, name)
    unknown = set(body.features) - set(m.feature_names)
    if unknown:
        raise HTTPException(422, f"unknown features: {sorted(unknown)}")
    results, ms = _run(request, m, [body.features], body.explain)
    return PredictResponse(model=m.name, model_version=m.meta["version"], task=m.task, result=results[0],
                           inference_ms=ms, warnings=_range_warnings(m, body.features))


@router.post("/models/{name}/predict/batch", response_model=BatchPredictResponse)
def predict_batch(name: str, body: BatchPredictRequest, request: Request):
    if len(body.rows) > settings.max_batch_size:
        raise HTTPException(413, f"batch too large (max {settings.max_batch_size})")
    m = _model(request, name)
    results, ms = _run(request, m, body.rows, False)
    return BatchPredictResponse(model=m.name, model_version=m.meta["version"], task=m.task, results=results, inference_ms=ms)


@router.get("/metrics")
def metrics(request: Request, window_s: int = Query(900, ge=30, le=3600)):
    return request.app.state.metrics.summary(window_s, bucket_s=max(window_s // 30, 1))


@router.get("/metrics/drift/{name}")
def drift(name: str, request: Request):
    m = _model(request, name)
    return request.app.state.metrics.drift(name, m.meta["features"], m.meta["target"])


@router.post("/metrics/reset")
def reset_metrics(request: Request):
    request.app.state.metrics.reset()
    return {"status": "reset"}
