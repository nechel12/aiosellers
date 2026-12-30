"""Enforce separate coverage floors rather than hiding weak branch coverage."""

import json
from pathlib import Path


def main() -> int:
    report = json.loads(Path("coverage.json").read_text(encoding="utf-8"))
    totals = report["totals"]
    lines = 100 * totals["covered_lines"] / totals["num_statements"]
    branches = 100 * totals["covered_branches"] / totals["num_branches"]
    print(f"Line coverage: {lines:.2f}%; branch coverage: {branches:.2f}%")
    # Initial floors: preserve the audit improvements; raise once the low-coverage
    # order/payment APIs have additional behavioral regression tests.
    # Keep the new transport and V2 endpoint regressions from disappearing
    # into the overall coverage figure.
    v2 = [
        item["summary"]
        for path, item in report["files"].items()
        if path.replace("\\", "/").startswith("aiosellers/ggsel/v2/")
    ]
    v2_statements = sum(item["num_statements"] for item in v2)
    v2_branch_count = sum(item["num_branches"] for item in v2)
    if not v2_statements or not v2_branch_count:
        print("GGsel V2 coverage is missing")
        return 1
    v2_lines = 100 * sum(item["covered_lines"] for item in v2) / v2_statements
    v2_branches = 100 * sum(item["covered_branches"] for item in v2) / v2_branch_count
    print(f"GGsel V2 line coverage: {v2_lines:.2f}%; branch coverage: {v2_branches:.2f}%")
    return int(lines < 74 or branches < 51 or v2_lines < 95 or v2_branches < 85)


if __name__ == "__main__":
    raise SystemExit(main())
