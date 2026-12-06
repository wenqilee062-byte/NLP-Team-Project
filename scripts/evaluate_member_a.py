"""Standalone entry point for member A's independent human evaluation."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from scholar_a.evaluation import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
