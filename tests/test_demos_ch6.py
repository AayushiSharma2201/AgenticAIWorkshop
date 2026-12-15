"""Chapter 6 (demos): d01 needs a key and Langfuse, and says which is missing."""

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def run_demo(tmp_path, **env):
    full_env = {**os.environ, "TARGET_REPO": str(tmp_path / "none"), **env}
    return subprocess.run([sys.executable, "-m", "demos.ch6.d01_feedback"], cwd=REPO_ROOT, env=full_env,
                          capture_output=True, text=True, timeout=60)


def test_d01_needs_a_key(tmp_path):
    result = run_demo(tmp_path, ANTHROPIC_API_KEY="")
    assert result.returncode == 1 and "needs ANTHROPIC_API_KEY" in result.stderr


def test_d01_needs_langfuse(tmp_path):
    result = run_demo(tmp_path, ANTHROPIC_API_KEY="not-used", LANGFUSE_HOST="")
    assert result.returncode == 1 and "This demo needs Langfuse" in result.stderr
