# MLStudio

End-to-end ML app: **train in a notebook → serve with FastAPI → use from a React UI**, deployed on AWS (a Lambda container image behind a Function URL) with the UI on Netlify and a GitHub Actions CI/CD pipeline.

Pick a model in the UI, change its inputs, and see the prediction, the timing, and which inputs drove the result.

| Model | Algorithm | Dataset | Task |
|---|---|---|---|
| Breast Cancer Wisconsin | XGBoost | 569 tumours, 30 measurements | classification |
| California Housing | XGBoost | 20,640 census blocks, 8 inputs | regression |
| Diabetes Progression | Linear Regression | 442 patients, 10 measurements | regression |
| Bike Sharing Demand | Random Forest | 17,379 hourly records, 12 inputs | regression |

```
├── notebooks/
│   ├── 01_train_xgboost.ipynb            # XGBoost: tuning with K-fold CV, evaluation, saves both XGBoost models
│   ├── 03_train_linear_regression.ipynb  # diabetes progression
│   ├── 04_train_random_forest.ipynb      # bike-sharing demand, tuned with K-fold CV
│   ├── mlstudio_common.py                # shared data loading / metrics / model export for 03 and 04
│   └── 02_inference_and_latency.ipynb    # benchmarks latency vs batch size / HTTP overhead
├── models/<name>/                        # written by the notebooks, read by the API
│   ├── {model.json, metadata.json}       # XGBoost models (native JSON, no pickle)
│   └── {model.joblib, metadata.json}     # scikit-learn models
├── backend/app/                          # FastAPI: api/routes.py, services/model_service.py, core/config.py, schemas.py
├── frontend/src/                         # React + Vite + Recharts (App.jsx, pages/PredictPage.jsx)
├── terraform/                            # AWS: Lambda + Function URL, ECR, IAM, GitHub OIDC role
├── .github/workflows/                    # ci.yml (tests/builds) and deploy-backend.yml (Lambda rollout)
├── scripts/                              # dev.sh (local), deploy.sh (build, push, update Lambda)
└── netlify.toml                          # frontend build settings
```

## Quick start

```bash
make setup      # venv + pip + npm (once)
make train      # runs all three training notebooks headless -> models/   (or one: make train-linear / train-forest / train-xgboost)
make dev        # starts API (:8000) + UI (:5173) together, Ctrl+C stops both
make test       # backend tests
```

## The ML

* Every notebook follows the same flow: load data → split (seed 42, 20 % test) → tune with K-fold cross-validation → evaluate **once** on the untouched test set against a do-nothing baseline → save to `models/`.
* **XGBoost** and **Random Forest** use `RandomizedSearchCV`. **Linear Regression** has nothing to tune, so cross-validation is only a stability check.
* Each model saves a `metadata.json` that drives the UI: feature ranges, descriptions, test metrics, baselines, importance, tuning trials and sample rows.
* Explanations ("what drove this result"): XGBoost uses its built-in SHAP contributions and Linear Regression uses exact coefficient × (value − average); both add up to the prediction. Random Forest uses an estimate (swap each input for its average and measure the change), which the UI labels as approximate.

## API

```bash
curl -s localhost:8000/api/models
curl -s -X POST localhost:8000/api/models/diabetes_linear_regression/predict -H 'content-type: application/json' \
  -d '{"features":{"age":50,"sex":1,"bmi":26,"bp":95,"s1":190,"s2":115,"s3":50,"s4":4,"s5":4.6,"s6":91},"explain":true}'
```

Numeric inputs outside the training range come back with `warnings`. Interactive docs are at `/docs`.

**Categorical inputs** (season, weather, weekday, …): each model's `metadata.json` lists the choices of every categorical feature as `{value, label}`. The model itself only sees the numeric code; the API converts for you, so a request can use the label (`"season": "Fall"`, case-insensitive) or the code (`"season": 4`). Anything else is rejected with a 422 that lists the valid choices. The UI builds its pills / dropdowns from the same metadata, so a new categorical model needs no frontend change. Add the choices where the dataset is loaded (`notebooks/mlstudio_common.py`, `cats(...)`).

## Deploying

* **Backend:** a push to `main` runs CI; if backend files changed (`backend/`, `models/`, `Dockerfile`, `scripts/deploy.sh`), the deploy workflow waits for approval, builds the image, pushes it to ECR, updates the Lambda function and health-checks it (rolling back automatically if it is unhealthy). Run `./scripts/deploy.sh` to do the same by hand.
* **Frontend:** Netlify builds `frontend/` on every push that changes it (settings in `netlify.toml`) and proxies `/api/*` to the load balancer via `frontend/public/_redirects`.
* **Infrastructure:** `terraform/` (applied by hand, not by CI). One uvicorn worker per container; scale by adding containers (autoscaling is 1–3 tasks at 60 % CPU).
* `models/*.joblib` must be loaded by the scikit-learn version that saved them, so `backend/requirements.txt` pins it.

| Env var (backend) | Example |
|---|---|
| `XGB_CORS_ORIGINS` | `["https://your-app.netlify.app"]` (JSON list; not needed behind the Netlify proxy) |

Older step-by-step guides ([DEPLOY.md](DEPLOY.md), [DEPLOY_CONSOLE.md](DEPLOY_CONSOLE.md)) describe an earlier App Runner / console setup.
