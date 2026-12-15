"""Chapter 2, Topic 19 (and Chapter 5): merge duplicate findings from different sources.

Two specialists often see the same line (the payments key logged at startup
is both a security and a compliance problem). Findings in the same file
within LINE_WINDOW lines are one finding: keep the higher severity, union the
categories and sources, and flag it when the specialists disagreed on
severity, because that disagreement is itself worth a human's attention.

Chapter 5: findings merge only if their CWEs agree (a finding with no CWE,
like most compliance findings, merges with any), so an SQL injection and a
race on the same line stay two findings. Sources include scanner tools.

Chapter 9: every merged finding gets a stable "id", so a person can accept
the risk of one specific finding (a PR label, a Temporal approval) and the
gate can match it on the next run of the same pull request.
"""

from __future__ import annotations

import hashlib

SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
LINE_WINDOW = 3


def rank(finding: dict) -> int:
    return SEVERITY_RANK.get(finding.get("severity", "info"), 0)


def _values(finding: dict, single: str, plural: str) -> set[str]:
    found = set(finding.get(plural, []))
    if finding.get(single):
        found.add(finding[single])
    return found


def same_weakness(group: list[dict], finding: dict) -> bool:
    cwes = {m["cwe"] for m in group if m.get("cwe")}
    return not finding.get("cwe") or cwes <= {finding["cwe"]}


def _combine(group: list[dict]) -> dict:
    base = max(group, key=rank)  # first of the highest severity
    merged = {k: v for k, v in base.items() if k != "source"}
    merged["categories"] = sorted(set().union(*(_values(f, "category", "categories") for f in group)))
    merged["sources"] = sorted(set().union(*(_values(f, "source", "sources") for f in group)))
    cwes = {f["cwe"] for f in group if f.get("cwe")}
    merged["cwe"] = cwes.pop() if cwes else None
    merged["severity_disagreement"] = len({f.get("severity") for f in group}) > 1
    merged["merged_from"] = len(group)
    if any(f.get("status") == "confirmed" for f in group):
        merged["status"] = "confirmed"  # one confirmation is enough for the group
    return merged


def merge(findings: list[dict]) -> dict:
    """Return {"findings": merged, highest severity first, "max_severity": ... or "none"}."""
    groups: list[list[dict]] = []
    for finding in sorted(findings, key=lambda f: (f.get("file", ""), f.get("line", 0))):
        group = next((g for g in groups if g[0].get("file") == finding.get("file") and
                      any(abs(m.get("line", 0) - finding.get("line", 0)) <= LINE_WINDOW for m in g)
                      and same_weakness(g, finding)), None)
        if group is None:
            groups.append([finding])
        else:
            group.append(finding)
    merged = sorted((_combine(g) for g in groups), key=rank, reverse=True)
    top = max(merged, key=rank)["severity"] if merged else "none"
    return {"findings": merged, "max_severity": top}


def finding_id(finding: dict) -> str:
    """Built from what stays put between runs: file, weakness and the quoted code.
    Not the line (it moves when code above changes) nor the title (the model rewords it)."""
    evidence = " ".join(str(finding.get("evidence", "")).split())
    weakness = finding.get("cwe") or finding.get("category") or ""
    return hashlib.sha256(f"{finding.get('file')}|{weakness}|{evidence}".encode()).hexdigest()[:10]


def merge_pools(*pools: list[dict]) -> dict:
    """Chapter 7: merge each pool on its own, then list them together. Detector
    findings and review-level notes are their own pools: merged into a nearby
    finding they would hide it or vanish into it."""
    parts = [merge(pool) for pool in pools]
    return {"findings": [{**f, "id": finding_id(f)} for part in parts for f in part["findings"]],
            "max_severity": max((part["max_severity"] for part in parts),
                                key=lambda sev: SEVERITY_RANK.get(sev, -1))}
