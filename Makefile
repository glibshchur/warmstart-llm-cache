.PHONY: help install test lint fmt redis redis-down replay router sharing proof curve layers mixes shadow shadow-score speed invalidation dashboard chart judge label baseline-price baseline prefix-price prefix needs-record bitext

help:
	@echo "make install   create the venv and install everything (uv sync)"
	@echo "make test      run the test suite (no API keys; the Redis tests are skipped without Redis)"
	@echo "make redis     start Redis in Docker, on port 6390"
	@echo "make redis-down  stop it"
	@echo "make replay    replay 1,000 questions through the fake caches (no API keys)"
	@echo "make router    score the router on the tuning questions (no API keys)"
	@echo "make sharing   do personal questions stay out of the shared cache? (no API keys)"
	@echo "make proof     are fewer than 1 in 100 reused replies wrong? (no API keys)"
	@echo "make curve     how often a match by meaning is right, at each threshold (no API keys)"
	@echo "make layers    replay the recorded baseline through the cache layers (needs Redis)"
	@echo "make mixes     all layers on three traffic mixes, partly estimated (needs Redis, a minute or two)"
	@echo "make shadow    what would be reused, with every customer still getting a fresh reply (needs Redis)"
	@echo "make shadow-score  is reuse ready? counts the verdicts a person wrote on the sheet"
	@echo "make speed     where the wait comes from, and what one call instead of two saves (needs Redis)"
	@echo "make invalidation  change a policy halfway and look for old replies (needs Redis)"
	@echo "make dashboard   make docs/dashboard.html, the page for a support lead (needs Redis)"
	@echo "make chart     redraw docs/images/precision-curve.svg from its results file"
	@echo "make judge     score the judges' verdicts on 800 semantic hits (no API keys)"
	@echo "make label     make the page for labelling 100 of them by hand"
	@echo "make baseline-price   what the no-cache run would cost (needs a key, spends nothing)"
	@echo "make baseline  the paid no-cache run: make baseline MAX_USD=3"
	@echo "make prefix-price   what measuring the provider cache would cost (spends nothing)"
	@echo "make prefix    the paid run: make prefix MAX_USD=1.5"
	@echo "make needs-record   paid: does the model notice it needs a record? MAX_USD=0.5"
	@echo "make lint      ruff lint + format check, same as CI"
	@echo "make fmt       auto-format and auto-fix"
	@echo "make bitext    rebuild the Bitext questions from the source file: make bitext CSV=..."

install:
	uv sync

test:
	uv run pytest -q -rs

redis:
	docker compose up -d --wait

redis-down:
	docker compose down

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

sharing:
	uv run python -m warmstart.run_sharing

proof:
	uv run python -m warmstart.run_proof

curve:
	uv run python -m warmstart.run_curve

layers:
	uv run python -m warmstart.run_layers

mixes:
	uv run python -m warmstart.run_mixes

shadow:
	uv run python -m warmstart.run_shadow

shadow-score:
	uv run python -m warmstart.run_shadow --score

speed:
	uv run python -m warmstart.run_speed

invalidation:
	uv run python -m warmstart.run_invalidation

dashboard:
	uv run python -m warmstart.run_dashboard

chart:
	uv run python -m warmstart.run_chart

judge:
	uv run python -m warmstart.run_judge

label:
	uv run python -m warmstart.run_judge --page

baseline-price:
	uv run python -m warmstart.baseline

baseline:
	uv run python -m warmstart.baseline --max-usd $(MAX_USD)

prefix-price:
	uv run python -m warmstart.run_prefix

prefix:
	uv run python -m warmstart.run_prefix --max-usd $(MAX_USD)

needs-record:
	uv run python -m warmstart.run_needs_record --max-usd $(MAX_USD)

bitext:
	uv run python -m warmstart.bitext $(CSV)
