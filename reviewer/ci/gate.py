"""Chapter 9, Topic 84: the merge gate, a pure function from a report to pass or fail.

No model, no network, no clock: the same report, config and overrides always
give the same decision, so every rule is unit-tested (tests/test_gate.py) and
demos/ch9/d01_gate_matrix.py prints all of them.

Rules (config/gate.yaml):
- an incomplete review fails, whatever else is true;
- a confirmed critical or high finding fails;
- a critical or high finding still in needs_human fails (a human looks first);
- a medium finding warns; low and info are ignored.
An override accepts the risk of one finding, by id. It counts only if it
names a finding in the report and comes from an allowed person: a label
applied by a user on the allow list, or a Temporal approval. Every override,
applied or not, is in the output with who, why and what happened to it.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import yaml

from reviewer.render import clean, code

DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "config" / "gate.yaml"


@dataclass(frozen=True)
class Override:
    finding_id: str
    by: str
    why: str
    source: str  # "label" | "temporal"


def load_config(path: Path | None = None) -> dict:
    return yaml.safe_load(Path(path or DEFAULT_CONFIG).read_text())


def overrides_from_approval(report: dict) -> list[Override]:
    """A Temporal accept_risk approval in the report, one override per finding id it names."""
    approval = report.get("approval") or {}
    if approval.get("decision") != "accept_risk":
        return []
    why = approval.get("note") or "accepted in the Temporal approval"
    return [Override(i, approval.get("by", "?"), why, "temporal") for i in approval.get("finding_ids", [])]


def _allowed(override: Override, config: dict) -> str | None:
    """None if the override may apply; else why not."""
    rules = config.get("overrides", {})
    if override.source == "label":
        users = {u.lower() for u in rules.get("allowed_users") or []}
        return None if override.by.lower() in users else f"{override.by} is not in overrides.allowed_users"
    if override.source == "temporal":
        return None if rules.get("accept_temporal_approvals", False) else "Temporal approvals are switched off"
    return f"unknown source {override.source!r}"


def evaluate(report: dict, config: dict, overrides: list[Override] = ()) -> dict:
    findings = report.get("findings", report.get("partial_findings", []))
    ids = {f.get("id") for f in findings}
    listed, accepted = [], set()
    for o in overrides:
        refused = _allowed(o, config) or (None if o.finding_id in ids else "no finding with this id")
        listed.append({**asdict(o), "applied": refused is None, "note": refused or "risk accepted"})
        if refused is None:
            accepted.add(o.finding_id)

    failures, warnings = [], []
    if report.get("status") != "complete" and config.get("fail_on_incomplete", True):
        stopped = ", ".join(f"{s.get('specialist')} ({s.get('stop_reason')})"
                            for s in report.get("incomplete_specialists", [])) or report.get("stop_reason", "?")
        failures.append(f"review incomplete: {stopped}")
    for f in findings:
        severity, status = f.get("severity"), f.get("status")
        what = f"{severity} {f.get('id')} {f.get('file')}:{f.get('line')}"
        blocking = (status == "confirmed" and severity in config.get("fail_on_confirmed", [])) or \
                   (status == "needs_human" and severity in config.get("fail_on_needs_human", []))
        if blocking and f.get("id") in accepted:
            warnings.append(f"{what}: risk accepted ({status})")
        elif blocking:
            failures.append(f"{what}: {status}")
        elif severity in config.get("warn_on", []):
            warnings.append(f"{what}: {status}")
    decision = "fail" if failures else "pass"
    return {"decision": decision, "exit_code": 1 if failures else 0, "failures": failures,
            "warnings": warnings, "overrides": listed}


def summary_md(result: dict) -> str:
    """The gate's part of the PR comment. Override reasons are people's text: cleaned too."""
    lines = [f"**Gate: {result['decision'].upper()}**"]
    lines += [f"- fail: {clean(x, 200)}" for x in result["failures"]]
    lines += [f"- warn: {clean(x, 200)}" for x in result["warnings"]]
    for o in result["overrides"]:
        lines.append(f"- override {code(clean(o['finding_id'], 20))} by {clean(o['by'], 40)} "
                     f"({o['source']}): {clean(o['why'], 200)}. {'Applied' if o['applied'] else 'Not applied'}: "
                     f"{clean(o['note'], 100)}")
    return "\n".join(lines)
