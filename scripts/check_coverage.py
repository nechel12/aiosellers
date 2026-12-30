"""Enforce separate coverage floors rather than hiding weak branch coverage."""

import json
from pathlib import Path


def main() -> int:
    totals = json.loads(Path("coverage.json").read_text(encoding="utf-8"))["totals"]
    lines = 100 * totals["covered_lines"] / totals["num_statements"]
    branches = 100 * totals["covered_branches"] / totals["num_branches"]
    print(f"Line coverage: {lines:.2f}%; branch coverage: {branches:.2f}%")
    # Initial floors: preserve the audit improvements; raise once the low-coverage
    # order/payment APIs have additional behavioral regression tests.
    return int(lines < 74 or branches < 51)


if __name__ == "__main__":
    raise SystemExit(main())
