"""Compare saved labels and predictions without sending any network requests."""

import argparse
import json
from pathlib import Path

from web_openness.validation import compare_labels


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", type=Path)
    parser.add_argument("capture", type=Path)
    parser.add_argument(
        "--also",
        action="append",
        default=[],
        type=Path,
        help="additional capture with distinct case IDs",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = compare_labels(args.labels, args.capture, others=args.also)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(report, indent=2) + "\n")
    print(json.dumps({key: value for key, value in report.items() if key != "results"}, indent=2))


if __name__ == "__main__":
    main()
