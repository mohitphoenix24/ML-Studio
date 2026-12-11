"""Loads exported model artifacts (XGBoost boosters and scikit-learn regressors) and serves predictions + explanations."""
from __future__ import annotations

import json
import logging
import time
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import xgboost as xgb

log = logging.getLogger(__name__)

# The scikit-learn models were trained on named columns; we predict from a plain array in the stored feature order
# (to_array), so this warning would be printed on every request without telling us anything.
warnings.filterwarnings("ignore", message="X does not have valid feature names")


class ModelNotFound(KeyError):
    pass


class InvalidInput(ValueError):
    pass


@dataclass
class LoadedModel:
    name: str
    meta: dict
    estimator: Any                      # xgb.Booster, or a fitted scikit-learn regressor
    engine: str                         # "xgboost" | "sklearn"
    feature_names: list[str] = field(init=False)

    def __post_init__(self):
        self.feature_names = [f["name"] for f in self.meta["features"]]
        # Categorical inputs: the model only sees numeric codes, the metadata maps label <-> code.
        self.categories = {f["name"]: f["categories"] for f in self.meta["features"] if f.get("categories")}
        self._code_of = {n: {c["label"].lower(): float(c["value"]) for c in cats} for n, cats in self.categories.items()}
        self._label_of = {n: {float(c["value"]): c["label"] for c in cats} for n, cats in self.categories.items()}

    @property
    def task(self) -> str:
        return self.meta["task"]

    def _encode(self, i: int, name: str, value: Any) -> float:
        """One input value -> the number the model was trained on. Categorical inputs accept the label or the code."""
        if name in self.categories:
            allowed = ", ".join(c["label"] for c in self.categories[name])
            if isinstance(value, str):
                code = self._code_of[name].get(value.strip().lower())
                if code is None:
                    raise InvalidInput(f"row {i}: {name}='{value}' is not a valid choice. Use one of: {allowed}")
                return code
            if float(value) in self._label_of[name]:
                return float(value)
            raise InvalidInput(f"row {i}: {name}={value:g} is not a valid code. Use one of: {allowed}")
        if isinstance(value, str):
            try:
                return float(value)
            except ValueError:
                raise InvalidInput(f"row {i}: {name} must be a number, got '{value}'") from None
        return float(value)

    def encode(self, rows: list[dict[str, Any]]) -> list[list[float]]:
        for i, r in enumerate(rows):
            missing = set(self.feature_names) - r.keys()
            if missing:
                raise InvalidInput(f"row {i}: missing features {sorted(missing)}")
        return [[self._encode(i, f, r[f]) for f in self.feature_names] for i, r in enumerate(rows)]

    def to_array(self, rows: list[dict[str, Any]]) -> np.ndarray:
        arr = np.array(self.encode(rows), dtype=np.float32)
        if not np.isfinite(arr).all():
            raise InvalidInput("features must be finite numbers")
        return arr

    def _display(self, name: str, code: float) -> float | str:
        """What the UI should show for an input: the label for a categorical input, the number otherwise."""
        return self._label_of[name][code] if name in self.categories else code

    def _contributions(self, arr: np.ndarray, raw: np.ndarray) -> np.ndarray:
        """Per-feature contributions, shape (rows, features + 1); the last column is the base value."""
        if self.engine == "xgboost":
            return self.estimator.predict(xgb.DMatrix(arr, feature_names=self.feature_names), pred_contribs=True)
        means = np.array([f["mean"] for f in self.meta["features"]], dtype=np.float64)
        arr = arr.astype(np.float64)
        if hasattr(self.estimator, "coef_"):
            # Linear model: exact. contribution = coefficient x (value - training mean); base = prediction at the mean.
            coef = np.ravel(self.estimator.coef_)
            out = np.empty((len(arr), arr.shape[1] + 1))
            out[:, :-1] = coef * (arr - means)
            out[:, -1] = float(self.estimator.intercept_) + float(coef @ means)
            return out
        # Any other model (e.g. random forest): swap each feature for its training mean and see how far the prediction moves.
        n, k = arr.shape
        swapped = np.repeat(arr[:, None, :], k, axis=1)                  # (n, k, k)
        swapped[:, np.arange(k), np.arange(k)] = means                   # feature j replaced in copy j
        moved = self.estimator.predict(swapped.reshape(n * k, k)).reshape(n, k)
        out = np.empty((n, k + 1))
        out[:, :-1] = raw[:, None] - moved
        out[:, -1] = float(self.estimator.predict(means[None, :])[0])
        return out

    def predict(self, rows: list[dict[str, Any]], explain: bool = False) -> tuple[list[dict], float]:
        """Returns (results, model_latency_ms). Latency covers matrix build + inference (+ explanation)."""
        t0 = time.perf_counter()
        encoded = self.encode(rows)
        arr = self.to_array(rows)
        if self.engine == "xgboost":
            raw = self.estimator.predict(xgb.DMatrix(arr, feature_names=self.feature_names))
        else:
            raw = np.asarray(self.estimator.predict(arr), dtype=np.float64)
        contribs = self._contributions(arr, raw) if explain else None
        latency_ms = (time.perf_counter() - t0) * 1000

        results = []
        for i, p in enumerate(raw):
            item: dict = {}
            if self.task == "regression":
                item["prediction"] = float(p)
            else:
                names = self.meta["target"]["class_names"]
                cls = int(p >= 0.5)
                item.update(prediction=names[cls], class_index=cls, probability=float(p if cls == 1 else 1 - p),
                            probabilities={names[0]: float(1 - p), names[1]: float(p)})
            if contribs is not None:
                c = contribs[i]
                item["explanation"] = {
                    "base_value": float(c[-1]),
                    "contributions": sorted(
                        ({"feature": f, "value": self._display(f, encoded[i][j]), "contribution": float(c[j])}
                         for j, f in enumerate(self.feature_names)),
                        key=lambda d: -abs(d["contribution"]),
                    ),
                    "unit": "log-odds" if self.task == "classification" else self.meta["target"]["unit"],
                    "exact": self.engine == "xgboost" or hasattr(self.estimator, "coef_"),
                }
            results.append(item)
        return results, latency_ms


class ModelRegistry:
    def __init__(self, artifacts_dir: Path):
        self.dir = artifacts_dir
        self.models: dict[str, LoadedModel] = {}

    def load_all(self) -> None:
        self.models.clear()
        if not self.dir.exists():
            log.warning("artifacts dir %s missing - run `make train`", self.dir)
            return
        for sub in sorted(p for p in self.dir.iterdir() if p.is_dir()):
            meta_p = sub / "metadata.json"
            if not meta_p.exists():
                continue
            if (sub / "model.json").exists():
                estimator = xgb.Booster()
                estimator.load_model(sub / "model.json")
                engine = "xgboost"
            elif (sub / "model.joblib").exists():
                estimator = joblib.load(sub / "model.joblib")
                if hasattr(estimator, "n_jobs"):
                    estimator.n_jobs = 1          # one request = one thread; the container has a fraction of a vCPU
                engine = "sklearn"
            else:
                continue
            meta = json.loads(meta_p.read_text())
            if engine == "sklearn" and meta["task"] != "regression":
                log.warning("skipping %s: scikit-learn models are served for regression only", sub.name)
                continue
            self.models[sub.name] = LoadedModel(sub.name, meta, estimator, engine)
            log.info("loaded model %s (%s, version %s)", sub.name, engine, meta["version"])

    def get(self, name: str) -> LoadedModel:
        if name not in self.models:
            raise ModelNotFound(name)
        return self.models[name]
