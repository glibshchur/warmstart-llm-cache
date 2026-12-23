"""What the README shows is what the results files say."""

import json
from pathlib import Path

from warmstart.dashboard import render
from warmstart.run_chart import CHART, draw
from warmstart.run_dashboard import PAGE


def newest(name: str) -> dict:
    return json.loads(sorted(Path("results").glob(f"*-{name}.json"))[-1].read_text())


def test_the_committed_report_matches_its_results():
    assert PAGE.read_text() == render(newest("dashboard"))


def test_the_committed_chart_matches_its_results():
    assert CHART.read_text() == draw(newest("curve-test"))
