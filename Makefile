.PHONY: help install test lint fmt replay bitext

help:
	@echo "make install   create the venv and install everything (uv sync)"
	@echo "make test      run the test suite (no API keys, no services needed)"
	@echo "make replay    replay 1,000 questions through the fake caches (no API keys)"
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

bitext:
	uv run python -m warmstart.bitext $(CSV)
