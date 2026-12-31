import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# el/ and app/ are script folders, not packages: make their modules importable.
sys.path[:0] = [str(ROOT / "el"), str(ROOT / "app")]
