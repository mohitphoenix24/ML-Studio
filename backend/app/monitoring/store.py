"""In-process metrics: latency percentiles, throughput, errors, and input/prediction drift.

Kept in memory (ring buffers) for the live dashboard. The same events also feed Prometheus
counters/histograms (see prometheus.py) so a real Prometheus/Grafana stack can scrape /metrics.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass

import numpy as np


@dataclass
class RequestEvent:
    ts: float
    route: str
    method: str
    status: int
    latency_ms: float            # full request time (what the client sees, server side)
    model_ms: float | None = None  # model-only inference time, if the request ran a model
    model: str | None = None


def _pct(arr: np.ndarray, q: float) -> float:
    return float(np.percentile(arr, q)) if arr.size else 0.0


class MetricsStore:
    def __init__(self, window: int = 5000, drift_window: int = 500):
        self._lock = threading.Lock()
        self.started_at = time.time()
        self.events: deque[RequestEvent] = deque(maxlen=window)
        self.total_requests = 0
        self.total_errors = 0
        self.predictions_served = 0
        self._inputs: dict[str, deque] = defaultdict(lambda: deque(maxlen=drift_window))
        self._outputs: dict[str, deque] = defaultdict(lambda: deque(maxlen=drift_window))

    # ---- recording -------------------------------------------------------------------
    def record_request(self, ev: RequestEvent) -> None:
        with self._lock:
            self.events.append(ev)
            self.total_requests += 1
            if ev.status >= 500:
                self.total_errors += 1

    def record_prediction(self, model: str, rows: np.ndarray, outputs: np.ndarray) -> None:
        with self._lock:
            self.predictions_served += len(rows)
            self._inputs[model].extend(rows)
            self._outputs[model].extend(outputs.tolist())

    def reset(self) -> None:
        with self._lock:
            self.events.clear()
            self.total_requests = self.total_errors = self.predictions_served = 0
            self._inputs.clear()
            self._outputs.clear()

    # ---- reporting -------------------------------------------------------------------
    def summary(self, window_s: int = 900, bucket_s: int = 30) -> dict:
        now = time.time()
        with self._lock:
            evs = [e for e in self.events if not e.route.startswith("/api/metrics") and e.ts >= now - window_s]
            total, errors, preds = self.total_requests, self.total_errors, self.predictions_served

        lat = np.array([e.latency_ms for e in evs])
        mdl = np.array([e.model_ms for e in evs if e.model_ms is not None])
        n_err = sum(1 for e in evs if e.status >= 500)
        n_4xx = sum(1 for e in evs if 400 <= e.status < 500)

        # time series, fixed-width buckets ending "now"
        n_buckets = max(window_s // bucket_s, 1)
        t0 = now - n_buckets * bucket_s
        buckets: list[list[RequestEvent]] = [[] for _ in range(n_buckets)]
        for e in evs:
            i = int((e.ts - t0) // bucket_s)
            if 0 <= i < n_buckets:
                buckets[i].append(e)
        series = []
        for i, b in enumerate(buckets):
            l = np.array([e.latency_ms for e in b])
            series.append({
                "t": t0 + (i + 1) * bucket_s,
                "requests": len(b),
                "rps": len(b) / bucket_s,
                "p50": _pct(l, 50) if b else None,
                "p95": _pct(l, 95) if b else None,
                "p99": _pct(l, 99) if b else None,
                "errors": sum(1 for e in b if e.status >= 500),
            })

        by_route: dict[str, list[RequestEvent]] = defaultdict(list)
        for e in evs:
            by_route[f"{e.method} {e.route}"].append(e)
        routes = []
        for k, v in by_route.items():
            l = np.array([e.latency_ms for e in v])
            routes.append({"route": k, "count": len(v), "p50": _pct(l, 50), "p95": _pct(l, 95),
                           "errors": sum(1 for e in v if e.status >= 500)})
        routes.sort(key=lambda r: -r["count"])

        # latency histogram (log-ish buckets, ms)
        edges = [0, 1, 2, 5, 10, 20, 50, 100, 250, 500, 1000, float("inf")]
        hist = []
        for lo, hi in zip(edges[:-1], edges[1:]):
            c = int(((lat >= lo) & (lat < hi)).sum()) if lat.size else 0
            hist.append({"label": f"{lo:g}–{hi:g}" if hi != float("inf") else f"{lo:g}+", "count": c})

        span = max(min(window_s, now - self.started_at), 1.0)
        return {
            "uptime_s": now - self.started_at,
            "window_s": window_s,
            "totals": {"requests": total, "errors": errors, "predictions": preds},
            "window": {
                "requests": len(evs),
                "rps": len(evs) / span,
                "error_rate": n_err / len(evs) if evs else 0.0,
                "client_error_rate": n_4xx / len(evs) if evs else 0.0,
                "latency_ms": {"p50": _pct(lat, 50), "p90": _pct(lat, 90), "p95": _pct(lat, 95), "p99": _pct(lat, 99),
                               "mean": float(lat.mean()) if lat.size else 0.0, "max": float(lat.max()) if lat.size else 0.0},
                "model_latency_ms": {"p50": _pct(mdl, 50), "p95": _pct(mdl, 95), "p99": _pct(mdl, 99),
                                     "mean": float(mdl.mean()) if mdl.size else 0.0},
            },
            "series": series,
            "routes": routes,
            "latency_histogram": hist,
        }

    def drift(self, model: str, features: list[dict], target: dict | None = None) -> dict:
        """Standardised mean shift of live inputs vs. training stats (|z| of the mean, in training-sigma units)."""
        with self._lock:
            rows = np.array(self._inputs.get(model, []), dtype=float)
            outs = np.array(self._outputs.get(model, []), dtype=float)
        n = len(rows)
        out = {"model": model, "n_samples": n, "features": [], "score": 0.0, "status": "insufficient_data"}
        if n < 20:
            return out
        shifts = []
        for j, f in enumerate(features):
            live_mean = float(rows[:, j].mean())
            shift = (live_mean - f["mean"]) / f["std"]
            # standard error of a mean of n samples is 1/sqrt(n) in sigma units -> normalise so noise ~ 1
            z = shift * np.sqrt(n)
            shifts.append(abs(shift))
            out["features"].append({"name": f["name"], "train_mean": f["mean"], "live_mean": live_mean,
                                    "shift_sigma": float(shift), "z": float(z)})
        out["features"].sort(key=lambda d: -abs(d["shift_sigma"]))
        out["score"] = float(np.mean(shifts))
        out["status"] = "ok" if out["score"] < 0.25 else "warning" if out["score"] < 0.6 else "drift"
        out["prediction_mean"] = float(outs.mean()) if outs.size else None
        return out
