from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException, Request

from ..core.config import settings
from ..schemas import BatchPredictRequest, BatchPredictResponse, PredictRequest, PredictResponse
from ..services.model_service import InvalidInput, LoadedModel, ModelNotFound

router = APIRouter(prefix="/api")
STARTED_AT = time.time()


def _model(request: Request, name: str) -> LoadedModel:
    try:
        return request.app.state.registry.get(name)
    except ModelNotFound:
        raise HTTPException(404, f"model '{name}' not found. Available: {list(request.app.state.registry.models)}")


def _range_warnings(m: LoadedModel, features: dict[str, float]) -> list[str]:
    """Flag inputs outside the training range: tree models can't extrapolate and any model gets less reliable there."""
    out = []
    for f in m.meta["features"]:
        v = features.get(f["name"])
        if f["name"] in m.categories:
            continue                       # a categorical input is either a valid choice or rejected with a 422
        if isinstance(v, (int, float)) and (v < f["min"] or v > f["max"]):
            out.append(f"{f['name']}={v:g} is outside the training range [{f['min']:g}, {f['max']:g}]")
    return out


def _run(m: LoadedModel, rows: list[dict], explain: bool):
    try:
        return m.predict(rows, explain=explain)
    except InvalidInput as e:
        raise HTTPException(422, str(e))


@router.get("/health")
async def health(request: Request):
    # async + O(1): runs on the event loop, not the threadpool that sync predict calls share. Under load
    # (e.g. the UI's 10k-request test) a sync health check queued behind predictions, exceeded the ECS
    # health-check timeout, and ECS killed a container that was only busy, not broken.
    reg = request.app.state.registry
    return {"status": "ok" if reg.models else "no_models", "models": list(reg.models), "uptime_s": time.time() - STARTED_AT}


@router.get("/models")
def list_models(request: Request):
    return [{"name": m.name, "title": m.meta["title"], "task": m.task, "version": m.meta["version"],
             "algorithm": m.meta["model"]["algorithm"], "n_features": len(m.feature_names), "description": m.meta["description"]}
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
    results, ms = _run(m, [body.features], body.explain)
    return PredictResponse(model=m.name, model_version=m.meta["version"], task=m.task, result=results[0],
                           inference_ms=ms, warnings=_range_warnings(m, body.features))


@router.post("/models/{name}/predict/batch", response_model=BatchPredictResponse)
def predict_batch(name: str, body: BatchPredictRequest, request: Request):
    if len(body.rows) > settings.max_batch_size:
        raise HTTPException(413, f"batch too large (max {settings.max_batch_size})")
    m = _model(request, name)
    results, ms = _run(m, body.rows, False)
    return BatchPredictResponse(model=m.name, model_version=m.meta["version"], task=m.task, results=results, inference_ms=ms)
