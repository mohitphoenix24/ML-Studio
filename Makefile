# PYTHONPATH= clears any inherited path (e.g. ROS workspaces) that can shadow the venv's packages.
PY  := PYTHONPATH= $(CURDIR)/.venv/bin/python
NB  := PYTHONPATH= PATH=$(CURDIR)/.venv/bin:$$PATH $(CURDIR)/.venv/bin/python -m jupyter

.PHONY: setup train train-xgboost train-linear train-forest notebook dev api ui test build clean-models

setup:                     ## create venv, install python + node deps
	python3 -m venv .venv
	.venv/bin/pip install -r backend/requirements-dev.txt -r notebooks/requirements.txt
	cd frontend && npm install

train: train-xgboost train-linear train-forest   ## train every model -> writes models/

train-xgboost:             ## 01: XGBoost (breast cancer + california housing)
	cd notebooks && $(NB) nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=1800 01_train_xgboost.ipynb

train-linear:              ## 03: linear regression (diabetes progression)
	cd notebooks && $(NB) nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=1800 03_train_linear_regression.ipynb

train-forest:              ## 04: random forest (bike sharing)
	cd notebooks && $(NB) nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=1800 04_train_random_forest.ipynb

notebook:                  ## open JupyterLab
	cd notebooks && $(NB) lab

dev:                       ## start backend + frontend together (Ctrl+C stops both)
	./scripts/dev.sh

api:                       ## FastAPI on :8000 (docs at /docs)
	cd backend && $(PY) -m uvicorn app.main:app --reload --port 8000

ui:                        ## React dev server on :5173 (proxies /api to :8000)
	cd frontend && npm run dev

test:
	cd backend && PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 $(PY) -m pytest -q

build:                     ## production build of the UI
	cd frontend && npm run build

clean-models:
	rm -rf models/*
