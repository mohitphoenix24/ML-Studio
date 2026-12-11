"""Shared helpers for the scikit-learn notebooks (03 linear regression on diabetes, 04 random forest on bike sharing).

Same data, same train/test split and same artifact format as 01_train_xgboost.ipynb, so the models are directly comparable
and the API can serve all of them. Each model is saved to models/<name>/{model.joblib, metadata.json}.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.datasets import fetch_openml, load_diabetes
from sklearn.dummy import DummyRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, median_absolute_error, r2_score
from sklearn.model_selection import train_test_split

SEED, TEST_SIZE = 42, 0.2
MODELS_DIR = Path(__file__).resolve().parent.parent / "models"

def cats(*labels, start=0) -> list[dict]:
    """Categorical input: label shown in the UI + the numeric code the model was trained on. cats("No", "Yes") -> 0/1."""
    return [{"value": start + i, "label": lab} for i, lab in enumerate(labels)]


def load_diabetes_progression() -> dict:
    """442 diabetes patients, 10 baseline measurements (real units), target = disease progression one year later."""
    b = load_diabetes(as_frame=True, scaled=False)
    info = {
        "age": ("Age", "years"), "sex": ("The dataset does not say which code is which; female/male is inferred from HDL cholesterol levels", None), "bmi": ("Body mass index", "kg/m²"),
        "bp": ("Average blood pressure", "mmHg"), "s1": ("Total serum cholesterol", "mg/dL"), "s2": ("LDL cholesterol (low-density)", "mg/dL"),
        "s3": ("HDL cholesterol (high-density)", "mg/dL"), "s4": ("Total cholesterol / HDL ratio", None),
        "s5": ("Log of serum triglycerides", None), "s6": ("Blood sugar level", "mg/dL"),
    }
    feature_info = {c: {"description": info[c][0], "unit": info[c][1], "group": None} for c in b.data.columns}
    feature_info["sex"]["categories"] = cats("Female", "Male", start=1)   # inferred, see notebook 03
    return dict(
        dataset="diabetes", title="Diabetes Progression", task="regression", X=b.data.astype("float64"), y=b.target.astype("float64"),
        feature_info=feature_info,
        target=dict(name="Disease progression", unit="points", class_names=None, positive_class=None),
        description="442 diabetes patients with 10 baseline measurements. Predict a score for how far the disease has progressed one year later (higher is worse).")


def load_bike_sharing() -> dict:
    """17,379 hourly records from a bike-share system (2011-2012); target = bikes rented in that hour."""
    b = fetch_openml(name="Bike_Sharing_Demand", version=2, as_frame=True, parser="auto")
    X = b.data.copy()
    X["season"] = X["season"].map({"spring": 1, "summer": 2, "fall": 3, "winter": 4})   # OpenML text -> original dataset codes 1-4
    X["weather"] = X["weather"].map({"clear": 1, "misty": 2, "rain": 3, "heavy_rain": 4})
    for c in ("holiday", "workingday"):
        X[c] = (X[c].astype(str) == "True").astype(int)
    X = X.astype("float64")
    info = {
        "season": ("Season of the year", None), "year": ("Year of the record (the system grew between the two years)", None), "month": ("Month of the year", None),
        "hour": ("Hour of the day (0-23)", "h"), "holiday": ("Public holiday", None), "weekday": ("Day of the week", None),
        "workingday": ("Working day (not a weekend or holiday)", None), "weather": ("Weather conditions", None),
        "temp": ("Air temperature", "°C"), "feel_temp": ("Feels-like temperature", "°C"), "humidity": ("Relative humidity (0-1)", None), "windspeed": ("Wind speed", "km/h"),
    }
    feature_info = {c: {"description": info[c][0], "unit": info[c][1], "group": None} for c in X.columns}
    # Text categories were turned into numeric codes above (the model only sees numbers). Keep the code <-> label mapping here so the
    # API and the UI can show and accept the labels instead of asking people to remember the codes.
    # Labels follow the calendar, checked against the data (code 1 = Dec-Mar, 2 = Mar-Jun, 3 = Jun-Sep, 4 = Sep-Dec). OpenML's own text
    # labels for this column ("spring" = 1 ...) are shifted by one season, so they are NOT used for display.
    feature_info["season"]["categories"] = cats("Winter", "Spring", "Summer", "Fall", start=1)
    feature_info["year"]["categories"] = cats("2011", "2012")
    feature_info["month"]["categories"] = cats("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December", start=1)
    feature_info["holiday"]["categories"] = cats("No", "Yes")
    feature_info["weekday"]["categories"] = cats("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
    feature_info["workingday"]["categories"] = cats("No", "Yes")
    feature_info["weather"]["categories"] = cats("Clear", "Misty", "Light rain", "Heavy rain", start=1)
    return dict(
        dataset="bike_sharing", title="Bike Sharing Demand", task="regression", X=X, y=b.target.astype("float64"),
        feature_info=feature_info,
        target=dict(name="Bikes rented", unit="bikes/hour", class_names=None, positive_class=None),
        description="Hourly records from a city bike-share system in 2011-2012. Predict how many bikes will be rented in an hour.")


def split(d: dict):
    """Identical to the XGBoost notebook (seed 42, 20 % test) so every model sees exactly the same test rows."""
    return train_test_split(d["X"], d["y"], test_size=TEST_SIZE, random_state=SEED)


def regression_metrics(y_true, pred) -> dict:
    return dict(rmse=float(np.sqrt(mean_squared_error(y_true, pred))), mae=float(mean_absolute_error(y_true, pred)),
                median_ae=float(median_absolute_error(y_true, pred)), r2=float(r2_score(y_true, pred)))


def mean_baseline(X_tr, y_tr, X_te, y_te) -> dict:
    return regression_metrics(y_te, DummyRegressor().fit(X_tr, y_tr).predict(X_te))


def _py(v):
    """numpy scalars -> plain Python so json.dumps works."""
    return v.item() if isinstance(v, np.generic) else v


def save_regressor(name: str, model, *, d: dict, splits, algorithm: str, best_params: dict, importance: list[dict],
                   tuning: dict | None = None, extra_model_info: dict | None = None) -> Path:
    """Write models/<name>/model.joblib + metadata.json in the format the API and UI read."""
    X_tr, X_te, y_tr, y_te = splits
    out_dir = MODELS_DIR / name
    out_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, out_dir / "model.joblib", compress=3)

    stats = [dict(name=c, description=d["feature_info"][c]["description"], unit=d["feature_info"][c]["unit"], group=d["feature_info"][c]["group"],
                  min=float(X_tr[c].min()), max=float(X_tr[c].max()), p01=float(X_tr[c].quantile(.01)), p99=float(X_tr[c].quantile(.99)),
                  mean=float(X_tr[c].mean()), std=float(X_tr[c].std(ddof=0)) or 1.0, median=float(X_tr[c].median()),
                  integer=bool(np.all(d["X"][c] == np.round(d["X"][c]))), categories=d["feature_info"][c].get("categories")) for c in X_tr.columns]
    for st in stats:   # every value in the data must have a label, or the UI could never produce it
        if st["categories"]:
            missing = set(d["X"][st["name"]].unique()) - {c["value"] for c in st["categories"]}
            assert not missing, f"{st['name']}: values {sorted(missing)} have no category label"
    counts, edges = np.histogram(y_tr, bins=20)
    idx = np.random.RandomState(SEED).choice(len(X_te), size=6, replace=False)
    now = datetime.now(timezone.utc)
    meta = dict(
        name=name, dataset=d["dataset"], title=d["title"], task=d["task"], description=d["description"], target=d["target"], features=stats,
        target_distribution=dict(counts=counts.tolist(), edges=[float(e) for e in edges]),
        model=dict(algorithm=algorithm, engine="sklearn", best_params={k: _py(v) for k, v in best_params.items()}, **(extra_model_info or {})),
        tuning=tuning,
        metrics=dict(test=regression_metrics(y_te, model.predict(X_te)), train=regression_metrics(y_tr, model.predict(X_tr)),
                     baselines=dict(mean_baseline=mean_baseline(X_tr, y_tr, X_te, y_te))),
        feature_importance=importance,
        examples=[dict(features={c: float(X_te.iloc[i][c]) for c in X_te.columns}, actual=float(y_te.iloc[i])) for i in idx],
        data=dict(n_train=int(len(X_tr)), n_test=int(len(X_te)), seed=SEED), env=dict(sklearn=sklearn.__version__),
        trained_at=now.isoformat(timespec="seconds"), version=now.strftime("%Y%m%d%H%M%S"))
    (out_dir / "metadata.json").write_text(json.dumps(meta, indent=2))
    return out_dir


def check_reload(name: str, splits) -> float:
    """Load the saved model back from disk and return its test RMSE (must equal the in-memory result)."""
    _, X_te, _, y_te = splits
    reloaded = joblib.load(MODELS_DIR / name / "model.joblib")
    return regression_metrics(y_te, reloaded.predict(X_te))["rmse"]


def size_mb(path: Path) -> float:
    return path.stat().st_size / 1e6
