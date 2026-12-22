"""API keys live only in a git-ignored .env. These tests fail if that stops being true."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).parent.parent


def test_env_file_is_ignored_by_git():
    # Exit code 0 means "ignored". The file doesn't have to exist.
    result = subprocess.run(["git", "check-ignore", "-q", ".env"], cwd=ROOT)
    assert result.returncode == 0


def names_with_values(path: Path) -> list[str]:
    """Names only, so a leaked key is never printed in a test log."""
    lines = [line for line in path.read_text().splitlines() if line and not line.startswith("#")]
    return [line.partition("=")[0] for line in lines if line.partition("=")[2].strip()]


def test_env_example_holds_names_only():
    assert names_with_values(ROOT / ".env.example") == []
