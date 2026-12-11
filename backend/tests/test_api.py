import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:   # triggers lifespan -> loads models
        yield c


def _row(client, name):
    meta = client.get(f"/api/models/{name}").json()
    return {f["name"]: f["median"] for f in meta["features"]}


def test_health_and_models(client):
    assert client.get("/api/health").json()["status"] == "ok"
    names = {m["name"] for m in client.get("/api/models").json()}
    assert {"california_housing", "breast_cancer"} <= names


def test_regression_predict_with_explanation(client):
    r = client.post("/api/models/california_housing/predict", json={"features": _row(client, "california_housing"), "explain": True})
    assert r.status_code == 200
    body = r.json()
    res = body["result"]
    assert 0 < res["prediction"] < 6
    # SHAP contributions + bias must reconstruct the prediction
    exp = res["explanation"]
    assert sum(c["contribution"] for c in exp["contributions"]) + exp["base_value"] == pytest.approx(res["prediction"], abs=1e-3)
    assert body["inference_ms"] > 0


def test_classification_predict(client):
    r = client.post("/api/models/breast_cancer/predict", json={"features": _row(client, "breast_cancer")})
    res = r.json()["result"]
    assert res["prediction"] in ("malignant", "benign")
    assert sum(res["probabilities"].values()) == pytest.approx(1.0)


def test_validation_errors(client):
    row = _row(client, "california_housing")
    assert client.post("/api/models/nope/predict", json={"features": row}).status_code == 404
    bad = dict(row); bad.pop("MedInc")
    assert client.post("/api/models/california_housing/predict", json={"features": bad}).status_code == 422
    assert client.post("/api/models/california_housing/predict", json={"features": {**row, "bogus": 1}}).status_code == 422
    assert client.post("/api/models/california_housing/predict", json={"features": {**row, "MedInc": "abc"}}).status_code == 422


def test_out_of_range_warning(client):
    row = _row(client, "california_housing"); row["MedInc"] = 1e6
    assert client.post("/api/models/california_housing/predict", json={"features": row}).json()["warnings"]


def test_batch(client):
    rows = [_row(client, "california_housing")] * 5
    r = client.post("/api/models/california_housing/predict/batch", json={"rows": rows})
    assert len(r.json()["results"]) == 5


def test_metrics_and_drift(client):
    client.post("/api/metrics/reset")
    row = _row(client, "california_housing")
    for _ in range(25):
        client.post("/api/models/california_housing/predict", json={"features": row})
    m = client.get("/api/metrics").json()
    predict_route = next(r for r in m["routes"] if r["route"].endswith("/predict"))
    assert predict_route["count"] == 25
    assert m["window"]["latency_ms"]["p95"] >= m["window"]["latency_ms"]["p50"] > 0
    assert m["totals"]["predictions"] == 25
    d = client.get("/api/metrics/drift/california_housing").json()
    assert d["n_samples"] == 25 and d["status"] in {"ok", "warning", "drift"}
    assert "http_requests_total" in client.get("/metrics").text
