# PYTHONPATH= clears any inherited path (e.g. ROS workspaces) that can shadow the venv's packages.
PY  := PYTHONPATH= $(CURDIR)/.venv/bin/python
NB  := PYTHONPATH= PATH=$(CURDIR)/.venv/bin:$$PATH .venv/bin/python -m jupyter

.PHONY: setup train notebook dev api ui test build clean-models

setup:                     ## create venv, install python + node deps
	python3 -m venv .venv
	.venv/bin/pip install -r backend/requirements-dev.txt -r notebooks/requirements.txt
	cd frontend && npm install

train:                     ## run the training notebook headlessly -> writes models/
	cd notebooks && $(NB) nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=1800 01_train_xgboost.ipynb

notebook:                  ## open JupyterLab
	cd notebooks && $(NB) lab

dev:                       ## start backend + frontend together (Ctrl+C stops both)
	./scripts/dev.sh

api:                       ## FastAPI on :8000 (docs at /docs, Prometheus at /metrics)
	cd backend && $(PY) -m uvicorn app.main:app --reload --port 8000

ui:                        ## React dev server on :5173 (proxies /api to :8000)
	cd frontend && npm run dev

test:
	cd backend && PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 $(PY) -m pytest -q

build:                     ## production build of the UI
	cd frontend && npm run build

clean-models:
	rm -rf models/*
