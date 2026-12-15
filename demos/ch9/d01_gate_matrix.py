"""Chapter 9, Topic 84: every combination the gate can see, and what it decides.

Offline: the gate is a pure function (reviewer/ci/gate.py) with
config/gate.yaml. No model, no network.
Run: python -m demos.ch9.d01_gate_matrix

Each row is one report with a single finding at the given severity (none =
no findings), in needs_human or confirmed, with or without an accept-risk
override from an allowed person.

Watch for: incomplete always fails, even with an override; an override
turns a blocking finding into a warning and is listed with who and why;
medium only warns; low and info never matter.
"""

from itertools import product

from demos.ch1.common import banner, table
from reviewer.ci import gate

SEVERITIES = ["critical", "high", "medium", "low", "info", "none"]


def report(status: str, severity: str, needs_human: bool) -> dict:
    findings = [] if severity == "none" else [{
        "id": "f00d", "file": "app.py", "line": 7, "severity": severity,
        "status": "needs_human" if needs_human else "confirmed"}]
    key = "findings" if status == "complete" else "partial_findings"
    extra = {} if status == "complete" else {"incomplete_specialists": [
        {"specialist": "compliance", "stop_reason": "max_steps"}]}
    return {"status": status, "max_severity": severity, key: findings, **extra}


def main() -> None:
    config = gate.load_config()
    accepted = [gate.Override("f00d", "security-lead", "fixed in the next release, ticket SEC-42", "temporal")]
    rows, counts = [], {"pass": 0, "fail": 0}
    for status, severity, needs_human, override in product(["complete", "incomplete"], SEVERITIES,
                                                           [False, True], [False, True]):
        result = gate.evaluate(report(status, severity, needs_human), config, accepted if override else [])
        counts[result["decision"]] += 1
        why = (result["failures"] or result["warnings"] or ["-"])[0]
        rows.append([status, severity, "yes" if needs_human else "no", "yes" if override else "no",
                     result["decision"].upper(), result["exit_code"], why[:58]])
    banner("Gate decisions (config/gate.yaml)")
    table(["status", "max severity", "needs_human", "override", "decision", "exit", "first reason"], rows)
    print(f"\n  {len(rows)} combinations: {counts['pass']} pass, {counts['fail']} fail")
    example = gate.evaluate(report("complete", "high", False), config, accepted)
    banner("How an override is reported")
    print(gate.summary_md(example))


if __name__ == "__main__":
    main()
