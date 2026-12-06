"""Read a frozen handoff locally: python scripts/read_handoff.py --handoff DIR."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from scholar_a.consumer import ConsumerError, handoff_summary, read_handoff  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate the frozen handoff and print its five pilot records; no network or .env access.")
    parser.add_argument("--handoff", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = handoff_summary(read_handoff(args.handoff))
    except ConsumerError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
