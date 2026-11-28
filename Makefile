PY ?= .venv/bin/python
DATA ?= data

.PHONY: help venv install lint format test generate run validate kpis export all incremental append compare-full spark clean

help:  ## Show targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

venv:  ## Create .venv
	python3 -m venv .venv

install: venv  ## Install package + dev tools into .venv
	$(PY) -m pip install --upgrade pip
	$(PY) -m pip install -e ".[dev]"

lint:  ## ruff lint + format check
	$(PY) -m ruff check .
	$(PY) -m ruff format --check .

format:  ## Auto-format
	$(PY) -m ruff format .
	$(PY) -m ruff check . --fix

test:  ## Run pytest (builds its own small lake)
	$(PY) -m pytest

generate:  ## Generate synthetic landing data
	$(PY) -m cclakehouse --data $(DATA) generate

run:  ## Bronze -> Silver -> Gold with the local engine
	$(PY) -m cclakehouse --data $(DATA) run --engine local

validate:  ## KPI parity check (gold vs independent recomputation)
	$(PY) -m cclakehouse --data $(DATA) validate

kpis:  ## Print KPI summary
	$(PY) -m cclakehouse --data $(DATA) kpis

export:  ## Export gold tables to Parquet for Power BI
	$(PY) -m cclakehouse --data $(DATA) export

all:  ## generate + run + validate + kpis
	$(PY) -m cclakehouse --data $(DATA) all

incremental:  ## Incremental run: only new landing files (see docs/incremental.md)
	$(PY) -m cclakehouse --data $(DATA) run --mode incremental

append:  ## Land one more batch of 2 days (for incremental demos)
	$(PY) -m cclakehouse --data $(DATA) generate --append --days 2

compare-full:  ## Prove incremental lake == full refresh over the same landing data
	$(PY) -m cclakehouse --data $(DATA) validate --compare-full

spark:  ## Run with PySpark + Delta (needs Java 11/17 and `pip install -e .[spark]`)
	$(PY) -m cclakehouse --data $(DATA) run --engine spark

clean:  ## Remove generated data and caches
	rm -rf $(DATA) .pytest_cache .pytest-tmp .ruff_cache spark-warehouse
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
