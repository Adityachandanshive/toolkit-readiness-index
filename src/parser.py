"""Parse ASSIGNMENT.md into apps.csv (id, category, app, hint)."""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import TypedDict


class AppSeed(TypedDict):
    id: int
    category: str
    app: str
    hint: str


CATEGORY_RE = re.compile(r"^(\d+)\.\s+(.+)$")


def parse_assignment_markdown(assignment_path: Path) -> list[AppSeed]:
    """Parse the 10 categories and 100 apps from ASSIGNMENT.md."""
    lines = [line.strip() for line in assignment_path.read_text(encoding="utf-8").splitlines()]
    apps: list[AppSeed] = []
    current_category = ""
    i = 0
    while i < len(lines):
        line = lines[i]
        cat_match = CATEGORY_RE.match(line)
        if cat_match and i + 3 < len(lines) and lines[i + 1] == "#" and lines[i + 2] == "App":
            current_category = cat_match.group(2).strip()
            i += 4  # skip "# / App / Website / hint"
            continue

        if current_category and line.isdigit():
            app_id = int(line)
            if i + 2 < len(lines):
                app_name = lines[i + 1]
                hint = lines[i + 2]
                apps.append(
                    {
                        "id": app_id,
                        "category": current_category,
                        "app": app_name,
                        "hint": hint,
                    }
                )
                i += 3
                continue
        i += 1

    if len(apps) != 100:
        raise ValueError(f"Expected 100 apps in {assignment_path}, parsed {len(apps)}")
    return apps


def write_apps_csv(apps: list[AppSeed], output_path: Path) -> None:
    """Write parsed apps to CSV with columns id, category, app, hint."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["id", "category", "app", "hint"])
        writer.writeheader()
        writer.writerows(apps)


def load_apps_csv(csv_path: Path) -> list[AppSeed]:
    """Load apps.csv back into structured rows."""
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        return [
            {
                "id": int(row["id"]),
                "category": row["category"],
                "app": row["app"],
                "hint": row["hint"],
            }
            for row in reader
        ]


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    parsed = parse_assignment_markdown(root / "ASSIGNMENT.md")
    write_apps_csv(parsed, root / "apps.csv")
    print(f"Wrote {len(parsed)} apps to {root / 'apps.csv'}")
