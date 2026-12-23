.PHONY: help install test lint fmt replay router baseline-price baseline needs-record bitext

help:
	@echo "make install   create the venv and install everything (uv sync)"
	@echo "make test      run the test suite (no API keys, no services needed)"
	@echo "make replay    replay 1,000 questions through the fake caches (no API keys)"
	@echo "make router    score the router on the tuning questions (no API keys)"
	@echo "make baseline-price   what the no-cache run would cost (needs a key, spends nothing)"
	@echo "make baseline  the paid no-cache run: make baseline MAX_USD=3"
	@echo "make needs-record   paid: does the model notice it needs a record? MAX_USD=0.5"
	@echo "make lint      ruff lint + format check, same as CI"
	@echo "make fmt       auto-format and auto-fix"
	@echo "make bitext    rebuild the Bitext questions from the source file: make bitext CSV=..."

install:
	uv sync

test:
	uv run pytest -q

lint:
	uv run ruff check .
	uv run ruff format --check .

fmt:
	uv run ruff format .
	uv run ruff check --fix .

replay:
	uv run python -m warmstart.run_fakes

router:
	uv run python -m warmstart.run_router

baseline-price:
	uv run python -m warmstart.baseline

baseline:
	uv run python -m warmstart.baseline --max-usd $(MAX_USD)

needs-record:
	uv run python -m warmstart.run_needs_record --max-usd $(MAX_USD)

bitext:
	uv run python -m warmstart.bitext $(CSV)
