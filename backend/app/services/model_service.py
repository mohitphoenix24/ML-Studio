"""Loads exported XGBoost artifacts and serves predictions + SHAP-style explanations."""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import xgboost as xgb

log = logging.getLogger(__name__)


class ModelNotFound(KeyError):
    pass


class InvalidInput(ValueError):
    pass


@dataclass
class LoadedModel:
    name: str
    meta: dict
    booster: xgb.Booster
    feature_names: list[str] = field(init=False)

    def __post_init__(self):
        self.feature_names = [f["name"] for f in self.meta["features"]]

    @property
    def task(self) -> str:
        return self.meta["task"]

    def to_matrix(self, rows: list[dict[str, float]]) -> xgb.DMatrix:
        missing = [{*self.feature_names} - rows[i].keys() for i in range(len(rows))]
        for i, m in enumerate(missing):
            if m:
                raise InvalidInput(f"row {i}: missing features {sorted(m)}")
        arr = np.array([[r[f] for f in self.feature_names] for r in rows], dtype=np.float32)
        if not np.isfinite(arr).all():
            raise InvalidInput("features must be finite numbers")
        return xgb.DMatrix(arr, feature_names=self.feature_names)

    def predict(self, rows: list[dict[str, float]], explain: bool = False) -> tuple[list[dict], float]:
        """Returns (results, model_latency_ms). Latency covers matrix build + inference (+ explanation)."""
        t0 = time.perf_counter()
        dm = self.to_matrix(rows)
        raw = self.booster.predict(dm)
        contribs = self.booster.predict(dm, pred_contribs=True) if explain else None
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
                        ({"feature": f, "value": rows[i][f], "contribution": float(c[j])}
                         for j, f in enumerate(self.feature_names)),
                        key=lambda d: -abs(d["contribution"]),
                    ),
                    "unit": "log-odds" if self.task == "classification" else self.meta["target"]["unit"],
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
            meta_p, model_p = sub / "metadata.json", sub / "model.json"
            if not (meta_p.exists() and model_p.exists()):
                continue
            booster = xgb.Booster()
            booster.load_model(model_p)
            self.models[sub.name] = LoadedModel(sub.name, json.loads(meta_p.read_text()), booster)
            log.info("loaded model %s (version %s)", sub.name, self.models[sub.name].meta["version"])

    def get(self, name: str) -> LoadedModel:
        if name not in self.models:
            raise ModelNotFound(name)
        return self.models[name]
