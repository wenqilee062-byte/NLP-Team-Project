"""Validate B's working return, not a formal evidence schema or its semantics."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from scholar_a.consumer import ConsumerError, validate_review_results  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check full/partial review worksheets without fetching sources or loading .env.")
    parser.add_argument("--handoff", type=Path, required=True)
    parser.add_argument("--results", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = validate_review_results(args.handoff, args.results)
    except ConsumerError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
