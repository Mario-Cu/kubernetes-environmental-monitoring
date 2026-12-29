PY ?= python3
VENV := .venv
BIN := $(VENV)/bin
CLUSTER := environment
# Always this cluster, whatever kubectl points at.
export KUBECONFIG := $(CURDIR)/out/kubeconfig

.PHONY: up open outage delete record down setup check serve gif

up: out                        ## Create a local cluster with kind and start everything
	kind get clusters 2>/dev/null | grep -qx $(CLUSTER) || kind create cluster --name $(CLUSTER)
	kind export kubeconfig --name $(CLUSTER)
	docker build -t envmon:local .
	kind load docker-image envmon:local --name $(CLUSTER)
	kubectl apply -k k8s
	kubectl -n environment rollout restart deployment/ingestor statefulset/station
	for w in statefulset/mosquitto statefulset/influxdb deployment/ingestor statefulset/station deployment/grafana; do \
		kubectl -n environment rollout status $$w --timeout=300s || exit 1; done

open:                          ## The dashboard, at http://localhost:3000
	kubectl -n environment port-forward service/grafana 3000:3000

outage:                        ## Switch off each part for 30 seconds and count lost readings
	$(PY) scripts/outage.py all

delete:                        ## Delete each pod and let Kubernetes replace it
	$(PY) scripts/outage.py all --delete

record:                        ## Record the outages that the web demo replays
	$(PY) scripts/outage.py all --record demo/data.json

down:                          ## Delete the cluster and everything in it
	kind delete cluster --name $(CLUSTER)

out:
	mkdir -p out

setup: $(BIN)/ruff             ## Create the Python environment

$(BIN)/ruff: pyproject.toml
	$(PY) -m venv $(VENV)
	$(BIN)/pip install -q -e '.[dev]'
	touch $@

check: setup                   ## Lint, types and tests
	$(BIN)/ruff format --check .
	$(BIN)/ruff check .
	$(BIN)/mypy
	$(BIN)/python -m pytest

serve:                         ## The web demo, at http://localhost:8000
	$(PY) -m http.server --directory demo 8000

gif:                           ## Record the web demo with headless Chrome
	cd scripts && npm install --silent
	node scripts/record_demo.mjs
