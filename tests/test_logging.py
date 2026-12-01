import subprocess
import sys


def test_importing_the_app_enables_info_logging() -> None:
    """Run in a fresh interpreter so pytest's own log handlers do not interfere."""
    code = (
        "import logging, python_ai.main;"
        "root = logging.getLogger();"
        "print(root.level == logging.INFO, bool(root.handlers))"
    )

    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.strip() == "True True"
