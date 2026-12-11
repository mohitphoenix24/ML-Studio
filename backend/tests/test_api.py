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


LINEAR, FOREST = "diabetes_linear_regression", "bike_sharing_random_forest"
PREDICTION_BOUNDS = {LINEAR: (0, 400), FOREST: (0, 1000)}   # plausible output range for each target


def test_all_models_listed_with_algorithm(client):
    models = {m["name"]: m for m in client.get("/api/models").json()}
    assert {"breast_cancer", "california_housing", LINEAR, FOREST} <= set(models)
    assert models["california_housing"]["algorithm"] == "XGBoost"
    assert models[LINEAR]["algorithm"] == "Linear Regression"
    assert models[FOREST]["algorithm"] == "Random Forest"


@pytest.mark.parametrize("name", [LINEAR, FOREST])
def test_sklearn_regressors_predict_and_explain(client, name):
    r = client.post(f"/api/models/{name}/predict", json={"features": _row(client, name), "explain": True})
    assert r.status_code == 200
    res = r.json()["result"]
    lo, hi = PREDICTION_BOUNDS[name]
    assert lo < res["prediction"] < hi
    contribs = res["explanation"]["contributions"]
    assert len(contribs) == len(_row(client, name))
    assert [abs(c["contribution"]) for c in contribs] == sorted((abs(c["contribution"]) for c in contribs), reverse=True)


def test_linear_regression_matches_its_coefficients_and_explanation_is_exact(client):
    meta = client.get(f"/api/models/{LINEAR}").json()
    row = _row(client, LINEAR)
    res = client.post(f"/api/models/{LINEAR}/predict", json={"features": row, "explain": True}).json()["result"]
    by_hand = meta["model"]["intercept"] + sum(meta["model"]["coefficients"][f] * v for f, v in row.items())
    assert res["prediction"] == pytest.approx(by_hand, abs=1e-4)
    exp = res["explanation"]
    assert exp["exact"] is True
    assert exp["base_value"] + sum(c["contribution"] for c in exp["contributions"]) == pytest.approx(res["prediction"], abs=1e-4)


def test_random_forest_explanation_is_flagged_as_an_estimate(client):
    res = client.post(f"/api/models/{FOREST}/predict", json={"features": _row(client, FOREST), "explain": True}).json()["result"]
    assert res["explanation"]["exact"] is False


def test_random_forest_learned_the_daily_rhythm(client):
    row = {**_row(client, FOREST), "workingday": 1, "holiday": 0}
    night = client.post(f"/api/models/{FOREST}/predict", json={"features": {**row, "hour": 3}}).json()["result"]["prediction"]
    rush = client.post(f"/api/models/{FOREST}/predict", json={"features": {**row, "hour": 17}}).json()["result"]["prediction"]
    assert rush > 3 * night   # evening rush hour is far busier than 3 a.m.
