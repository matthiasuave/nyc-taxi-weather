# Pipeline steps. Paths are absolute so dbt and DuckDB work from any directory.
PY          := .venv/bin/python
DBT         := .venv/bin/dbt
export LANDING_DIR := $(CURDIR)/data/landing
export DUCKDB_PATH := $(CURDIR)/data/warehouse.duckdb
DBT_ARGS    := --project-dir dbt --profiles-dir dbt

START_MONTH ?= 2026-01
N_MONTHS    ?= 3

.PHONY: all setup pipeline extract build docs snapshot app metrics test clean

setup:            ## create venv, install pinned Python and dbt packages (needs python3.12)
	python3.12 -m venv .venv && $(PY) -m pip install -q -r requirements.txt && $(DBT) deps $(DBT_ARGS)

pipeline: extract build snapshot   ## everything: download, dbt build, checked snapshot

all: setup pipeline app   ## one command: install, run the pipeline, then serve the dashboard on :8501

extract:          ## pull trips, zones and weather into data/landing/
	$(PY) el/extract_load.py --start $(START_MONTH) --months $(N_MONTHS)

build:            ## dbt seeds, models and tests in dependency order; stops on a failed test
	$(DBT) build $(DBT_ARGS)

docs:             ## dbt docs and lineage on :8080
	$(DBT) docs generate $(DBT_ARGS) && $(DBT) docs serve $(DBT_ARGS) --port 8080

snapshot:         ## query the semantic layer, check it against gold, write app/snapshot/ for hosting
	$(PY) app/semantic.py --snapshot

METRICS ?= --saved-query weather_effect_by_borough_hour --order pickup_borough__borough,weather_hour__hour_of_day
metrics:          ## query the semantic layer; override with METRICS="--metrics ... --group-by ..."
	cd dbt && DBT_PROFILES_DIR=. ../.venv/bin/mf query $(METRICS)

test:             ## Python unit tests; no network or warehouse needed
	.venv/bin/pytest

app:              ## run the dashboard on :8501
	.venv/bin/streamlit run app/app.py

clean:
	rm -rf data/warehouse.duckdb dbt/target dbt/logs
