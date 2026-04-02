"""conftest.py — make the repo root importable without editable install."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
