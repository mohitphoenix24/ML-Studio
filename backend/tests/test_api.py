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


# ---------- categorical inputs: the UI sends labels ("Fall"); the model only ever sees numeric codes ----------

def _predict(client, name, features, explain=False):
    return client.post(f"/api/models/{name}/predict", json={"features": features, "explain": explain})


def test_metadata_lists_category_labels_only_for_categorical_inputs(client):
    feats = {f["name"]: f for f in client.get(f"/api/models/{FOREST}").json()["features"]}
    assert [c["label"] for c in feats["season"]["categories"]] == ["Winter", "Spring", "Summer", "Fall"]   # calendar order, checked against the data
    assert [c["value"] for c in feats["season"]["categories"]] == [1, 2, 3, 4]
    assert len(feats["month"]["categories"]) == 12 and len(feats["weekday"]["categories"]) == 7
    assert not feats["hour"].get("categories") and not feats["temp"].get("categories")
    assert not any(f.get("categories") for f in client.get("/api/models/california_housing").json()["features"])   # untouched models


def test_category_label_and_code_give_identical_predictions(client):
    row = _row(client, FOREST)
    by_code = _predict(client, FOREST, {**row, "season": 3, "weather": 2, "weekday": 6}).json()["result"]["prediction"]
    by_label = _predict(client, FOREST, {**row, "season": "Summer", "weather": "Misty", "weekday": "Saturday"}).json()["result"]["prediction"]
    sloppy = _predict(client, FOREST, {**row, "season": "  sUMMER ", "weather": "misty", "weekday": "SATURDAY"}).json()["result"]["prediction"]
    assert by_code == by_label == sloppy


def test_category_choice_really_changes_the_prediction(client):
    row = {**_row(client, FOREST), "hour": 17, "workingday": "Yes"}
    clear = _predict(client, FOREST, {**row, "weather": "Clear"}).json()["result"]["prediction"]
    heavy = _predict(client, FOREST, {**row, "weather": "Heavy rain"}).json()["result"]["prediction"]
    assert clear != heavy


@pytest.mark.parametrize("bad", ["monsoon", "", 2.5, 9, 0])
def test_invalid_category_is_rejected_with_the_allowed_choices(client, bad):
    r = _predict(client, FOREST, {**_row(client, FOREST), "season": bad})
    assert r.status_code == 422
    assert "Winter, Spring, Summer, Fall" in r.json()["detail"]


def test_categorical_inputs_never_trigger_range_warnings(client):
    assert _predict(client, FOREST, {**_row(client, FOREST), "season": "Winter", "holiday": "Yes"}).json()["warnings"] == []


def test_explanation_shows_labels_for_categories_and_numbers_for_the_rest(client):
    row = {**_row(client, FOREST), "season": "Fall", "weather": "Light rain", "temp": 21.5}
    contribs = {c["feature"]: c["value"] for c in _predict(client, FOREST, row, explain=True).json()["result"]["explanation"]["contributions"]}
    assert contribs["season"] == "Fall" and contribs["weather"] == "Light rain"
    assert contribs["temp"] == pytest.approx(21.5)


def test_numeric_inputs_accept_numeric_strings_but_not_words(client):
    row = _row(client, FOREST)
    assert _predict(client, FOREST, {**row, "temp": "20"}).status_code == 200
    r = _predict(client, FOREST, {**row, "temp": "warm"})
    assert r.status_code == 422 and "temp" in r.json()["detail"]


def test_label_for_a_numeric_only_model_is_rejected_and_batch_accepts_labels(client):
    row = _row(client, FOREST)
    assert _predict(client, "california_housing", {**_row(client, "california_housing"), "MedInc": "high"}).status_code == 422
    rows = [{**row, "season": s} for s in ("Winter", "Spring", "Summer", "Fall")]
    r = client.post(f"/api/models/{FOREST}/predict/batch", json={"rows": rows})
    assert r.status_code == 200 and len(r.json()["results"]) == 4
    assert client.post(f"/api/models/{FOREST}/predict/batch", json={"rows": [{**row, "season": "nope"}]}).status_code == 422


def test_binary_category_on_the_linear_model(client):
    row = _row(client, LINEAR)
    a = _predict(client, LINEAR, {**row, "sex": "Code 1"}).json()["result"]["prediction"]
    b = _predict(client, LINEAR, {**row, "sex": 1}).json()["result"]["prediction"]
    c = _predict(client, LINEAR, {**row, "sex": "Code 2"}).json()["result"]["prediction"]
    assert a == b and a != c
