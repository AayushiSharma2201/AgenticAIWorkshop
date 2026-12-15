"""Chapter 5, Topic 52: findings as SARIF 2.1.0, checked against a schema. Offline.

Run: python -m demos.ch5.d03_sarif

Builds SARIF from a fixed review output for the sqli seed (no model call):
one confirmed SQL injection and one scanner disagreement a human must
look at. Then validates it.

The schema used is tests/data/sarif-2.1.0-subset.schema.json, written for
this course: it checks the structure this reviewer emits (version, run,
tool driver, rules with CWE tags and security-severity, results with
level, message and a repo-relative location). It is NOT the official OASIS
SARIF 2.1.0 schema, which is far larger; the official one was not vendored.

Watch for:
- level comes from severity: high -> "error", medium -> "warning".
- Each rule carries "external/cwe/cwe-89"-style tags and a numeric
  "security-severity" string, which GitHub code scanning uses to rank alerts.
- Locations are repo-relative, so annotations land on the right line.
- An incomplete review would set invocations[0].executionSuccessful=false.
"""

import json
from pathlib import Path

import jsonschema

from demos.ch1.common import banner, target_and_key
from reviewer.sarif import build_sarif

SCHEMA = Path(__file__).resolve().parents[2] / "tests" / "data" / "sarif-2.1.0-subset.schema.json"


def fixed_output(entry: dict) -> dict:
    line = entry["expected"][0]["line"]
    return {"status": "complete", "commit": entry["sha"], "max_severity": "high", "findings": [
        {"file": "app.py", "line": line, "severity": "high", "category": "security", "cwe": "CWE-89",
         "title": "SQL built from ?q= and ?sort= with an f-string",
         "recommendation": "Use ? parameters for q; check sort against an allow-list of columns.",
         "status": "confirmed", "sources": ["bandit", "security"]},
        {"file": "app.py", "line": line + 1, "severity": "medium", "category": "security", "cwe": None,
         "title": "semgrep exists-then-open: needs a human", "recommendation": "Scanner disagreement.",
         "status": "needs_human", "sources": ["semgrep"]},
    ]}


def main() -> None:
    _, key = target_and_key()
    sarif = build_sarif(fixed_output(next(e for e in key if e["id"] == "sqli")))
    banner("SARIF 2.1.0 for the sqli seed")
    print(json.dumps(sarif, indent=2))

    banner("Validation (course subset schema, not the official OASIS schema)")
    errors = list(jsonschema.Draft7Validator(json.loads(SCHEMA.read_text())).iter_errors(sarif))
    print("  valid" if not errors else "\n".join(f"  INVALID: {e.message}" for e in errors))
    for result in sarif["runs"][0]["results"]:
        loc = result["locations"][0]["physicalLocation"]
        print(f"  {result['ruleId']:<22} {result['level']:<8} {loc['artifactLocation']['uri']}:"
              f"{loc['region']['startLine']}")
    for rule in sarif["runs"][0]["tool"]["driver"]["rules"]:
        print(f"  rule {rule['id']:<22} tags={rule['properties']['tags']} "
              f"security-severity={rule['properties']['security-severity']}")


if __name__ == "__main__":
    main()
