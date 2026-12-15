"""Chapter 0 (course setup): print the full commit SHA for a seed.

    python scripts/sha.py sqli
    python -m reviewer.run_review $(python scripts/sha.py sqli)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

KEY_PATH = Path(__file__).resolve().parents[1] / "work" / "seeds.json"


def load_key(path: Path = KEY_PATH) -> list[dict]:
    if not path.exists():
        sys.exit(f"{path} not found. Run: python scripts/make_target_repo.py")
    return json.loads(path.read_text())


def sha_for(seed_id: str, key: list[dict]) -> str:
    for entry in key:
        if entry["id"] == seed_id:
            return entry["sha"]
    known = ", ".join(entry["id"] for entry in key)
    sys.exit(f"Unknown seed {seed_id!r}. Known seeds: {known}")


def main(argv: list[str]) -> None:
    if len(argv) != 2:
        sys.exit("usage: python scripts/sha.py <seed-id>")
    # Only the SHA goes to stdout so $(...) substitution stays clean.
    print(sha_for(argv[1], load_key()))


if __name__ == "__main__":
    main(sys.argv)
