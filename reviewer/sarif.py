"""Chapter 5, Topic 52: write review findings as SARIF 2.1.0.

SARIF is the format code-scanning tools share: GitHub code scanning, IDE
plugins and most CI dashboards read it, so findings show up as annotations
on the lines they are about, next to every other scanner's results.

One run; the tool driver is "agentic-reviewer"; one rule per CWE used.
The "security-severity" property (a number as a string) is what GitHub uses
to rank alerts: 9.0+ critical, 7.0-8.9 high, 4.0-6.9 medium, below 4 low.
"""

from __future__ import annotations

import json
from pathlib import Path

from reviewer.cwe import CWES

SCHEMA_URI = "https://json.schemastore.org/sarif-2.1.0.json"
LEVEL = {"critical": "error", "high": "error", "medium": "warning", "low": "note", "info": "note"}
SECURITY_SEVERITY = {"critical": "9.5", "high": "8.0", "medium": "5.5", "low": "3.0", "info": "1.0"}
OTHER_RULE = "review/uncategorised"  # e.g. a scanner disagreement without a CWE


def rule_for(rule_id: str) -> dict:
    if rule_id == OTHER_RULE:
        return {"id": OTHER_RULE, "name": "UncategorisedFinding",
                "shortDescription": {"text": "Finding without a known CWE"},
                "help": {"text": "Needs a human: no CWE was assigned (for example a scanner "
                                 "hit no reviewer finding explains)."},
                "properties": {"tags": ["security"], "security-severity": SECURITY_SEVERITY["medium"]}}
    cwe = CWES[rule_id]
    number = rule_id.split("-")[1]
    return {"id": rule_id, "name": cwe.short, "shortDescription": {"text": cwe.name},
            "fullDescription": {"text": cwe.description},
            "help": {"text": f"{cwe.description} See https://cwe.mitre.org/data/definitions/{number}.html"},
            "properties": {"tags": ["security", f"external/cwe/cwe-{number}"],
                           "security-severity": SECURITY_SEVERITY[cwe.severity]}}


def build_sarif(output: dict) -> dict:
    """SARIF for a review output (findings, or partial_findings when incomplete)."""
    findings = output.get("findings", output.get("partial_findings", []))
    rule_ids = sorted({f["cwe"] if f.get("cwe") in CWES else OTHER_RULE for f in findings})
    index = {rule_id: i for i, rule_id in enumerate(rule_ids)}
    results = []
    for f in findings:
        rule_id = f["cwe"] if f.get("cwe") in CWES else OTHER_RULE
        results.append({
            "ruleId": rule_id, "ruleIndex": index[rule_id], "level": LEVEL.get(f.get("severity"), "warning"),
            "message": {"text": f"{f.get('title', '')}. {f.get('recommendation', '')}".strip()},
            "locations": [{"physicalLocation": {
                "artifactLocation": {"uri": f["file"].removeprefix("./")},  # repo-relative
                "region": {"startLine": int(f["line"])}}}],
            "properties": {"severity": f.get("severity"), "status": f.get("status"),
                           "sources": f.get("sources", [])},
        })
    return {"$schema": SCHEMA_URI, "version": "2.1.0", "runs": [{
        "tool": {"driver": {"name": "agentic-reviewer",
                            "rules": [rule_for(rule_id) for rule_id in rule_ids]}},
        # An incomplete review is not a clean one: say so where SARIF readers look.
        "invocations": [{"executionSuccessful": output.get("status") == "complete"}],
        "properties": {"commit": output.get("commit", ""), "status": output.get("status")},
        "results": results}]}


def write_sarif(path: Path, output: dict) -> None:
    Path(path).write_text(json.dumps(build_sarif(output), indent=2) + "\n")
