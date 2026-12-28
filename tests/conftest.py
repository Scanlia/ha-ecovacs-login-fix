"""Make the integration of this repository the one that is tested."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1]))
for name in [n for n in sys.modules if n.split(".")[0] == "custom_components"]:
    del sys.modules[name]
import custom_components.ecovacs  # noqa: E402, F401
