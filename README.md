# MLStudio

End-to-end ML app: **train in a notebook → serve with FastAPI → use from a React UI**, with live latency/throughput/drift monitoring.

```
xgb-mlops-platform/
├── notebooks/
│   ├── 01_train_xgboost.ipynb        # ALL the ML: data, CV hyperparameter tuning, evaluation, saves the models
│   ├── 02_inference_and_latency.ipynb# loads saved models, benchmarks latency vs batch size / HTTP overhead
│   └── requirements.txt
├── models/                           # written by notebook 01, read by the API
│   ├── california_housing/{model.json, model.pkl, metadata.json}
│   └── breast_cancer/{model.json, model.pkl, metadata.json}
├── backend/                          # FastAPI
│   ├── app/
│   │   ├── main.py                   # app factory, lifespan loads models, /metrics (Prometheus)
│   │   ├── api/routes.py             # /api/models, /predict, /predict/batch, /api/metrics, /api/metrics/drift
│   │   ├── services/model_service.py # model registry, prediction + SHAP explanations
│   │   ├── monitoring/               # latency middleware, in-memory metric store, Prometheus instruments
│   │   ├── core/config.py            # settings (env prefix XGB_)
│   │   └── schemas.py
│   └── tests/
├── frontend/                         # React + Vite + Recharts
│   └── src/{App.jsx, pages/{PredictPage,MonitorPage,ModelPage}.jsx, components/, lib/}
├── scripts/dev.sh                    # start backend + frontend together
└── Makefile
```

## Quick start

```bash
make setup      # venv + pip + npm (once)
make train      # runs notebook 01 headless -> models/   (or: make notebook, then Run All)
make dev        # starts API (:8000) + UI (:5173) together, Ctrl+C stops both
# or separately: make api  /  make ui
make test       # backend tests
```

## The ML (notebook 01)

* Datasets from `sklearn.datasets`: **California Housing** (regression, 8 features) and **Breast Cancer Wisconsin** (classification, 30 features).
* **Hyperparameter validation:** `RandomizedSearchCV` over 9 XGBoost parameters, 40 candidates × 5-fold CV (stratified for classification), scored on the *train split only*. Train-vs-validation scores are kept per candidate so over-fitting is visible.
* The untouched **test set** is used once, after tuning, and compared against baselines (mean/prior, Ridge/Logistic).
* Models are saved in XGBoost's native JSON format (no pickle) with a `metadata.json` that drives the UI (feature ranges, metrics, tuned params, CV trials, learning curve, importance, sample rows).

## The app

| Page | What it does |
|---|---|
| **Predict** | Form generated from the model's metadata (inputs, sliders, ranges). Load a real example, randomise, run. Shows the prediction, model-vs-round-trip latency, out-of-range warnings, and a SHAP "why this prediction" chart. |
| **Monitoring** | p50/p95/p99 latency over time, throughput, latency histogram, per-endpoint stats, 5xx rate, and **input drift** vs. the training distribution. A traffic simulator generates load (with optional drifted inputs). |
| **Model** | Test metrics vs baselines, learning curve, feature importance, chosen hyperparameters, top CV trials. |

API metrics are also exposed at `GET /metrics` in Prometheus format (`http_request_duration_seconds`, `model_inference_duration_seconds`, `predictions_total`, …).

## API

```bash
curl -s localhost:8000/api/models
curl -s -X POST localhost:8000/api/models/california_housing/predict -H 'content-type: application/json' \
  -d '{"features":{"MedInc":5,"HouseAge":20,"AveRooms":6,"AveBedrms":1,"Population":1500,"AveOccup":3,"Latitude":34,"Longitude":-118},"explain":true}'
```

## Notes

* Tree models can't extrapolate. The API returns `warnings` for inputs outside the training range, and the drift panel flags sustained shifts.
* Dashboard metrics live in memory (reset on restart); use the Prometheus endpoint for durable history.
* If your shell exports a `PYTHONPATH` (e.g. a ROS workspace), the Makefile clears it so it can't shadow the venv.

## Deploying

Full step-by-step (ECR, App Runner, Vercel, availability tests): see [DEPLOY.md](DEPLOY.md).

**Backend (Docker → AWS).** `docker build -t xgb-api .` (from the project root; the image bakes in `models/`), or `docker compose up --build` to try it locally on :8000.
Push the image to ECR and run it on App Runner (simplest, gives you https) or ECS Fargate behind an ALB (needs an ACM certificate for https). Port 8000, health check `GET /api/health`.
Keep it at **one worker per container** (metrics live in process memory) and scale by adding containers.

| Env var (backend) | Example |
|---|---|
| `XGB_CORS_ORIGINS` | `["https://your-app.vercel.app"]` (JSON list) |

**Frontend (static → Vercel / Netlify).** Root directory `frontend`, build `npm run build`, output `dist`.
Set `VITE_API_URL` to the backend's public **https** URL (build-time variable; redeploy after changing it).
Routing is hash-based, so no rewrite rules are needed.
