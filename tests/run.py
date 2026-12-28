"""Run the tests on Home Assistant 2026.12: python tests/run.py [pytest arguments]

homeassistant must be imported before anything imports httpx, and the released
pytest-homeassistant-custom-component still expects a helper that is gone.
"""

import homeassistant  # noqa: F401  # isort: skip
import sys
from pathlib import Path

import pytest
from homeassistant.components import logger

if not hasattr(logger, "_clear_logger_overwrites"):
    logger._clear_logger_overwrites = lambda hass: None

sys.exit(
    pytest.main(
        ["-q", "-o", "asyncio_mode=auto", "-p", "no:cacheprovider", "--show-capture=no"]
        + (sys.argv[1:] or [str(Path(__file__).parent / "test_position.py")])
    )
)
