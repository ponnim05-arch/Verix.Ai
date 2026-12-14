import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "compare_vision_models.py"


def test_script_exits_clearly_without_a_key():
    env = {k: v for k, v in os.environ.items() if k != "OPENROUTER_API_KEY"}
    run = subprocess.run(
        [sys.executable, str(SCRIPT), "--models", "openai/gpt-6.1-terra"],
        capture_output=True, text=True, env=env,
    )
    assert run.returncode == 2
    assert "OPENROUTER_API_KEY" in run.stderr
