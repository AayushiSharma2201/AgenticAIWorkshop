"""Chapter 9, Topic 82: publish a review to Bitbucket Cloud from inside Pipelines.

- A Code Insights report on the commit (report type SECURITY, PASSED or
  FAILED from the gate, data fields for status, max severity and counts),
  then its annotations in bulk, at most 100 per request.
- Inside Pipelines both go through the proxy at localhost:29418, to the
  plain-HTTP address http://api.bitbucket.org/2.0/..., as Atlassian's Code
  Insights docs describe: the proxy adds the credentials, so no token is
  needed or stored.
- The PR comment is different: the proxy does not cover it. It needs a
  repository access token in a secured variable (BITBUCKET_ACCESS_TOKEN);
  without one the comment is skipped with a warning. The comment is found
  again by its marker and edited, never duplicated.
Bitbucket pull requests have no labels, so accept-risk overrides there come
only from Temporal approvals.
"""

from __future__ import annotations

import os
import sys

from reviewer import render
from reviewer.ci import gate as gate_module
from reviewer.ci.http import request

PROXY = "http://localhost:29418"
INSIGHTS_API = "http://api.bitbucket.org/2.0"  # plain HTTP: the proxy upgrades it
API = "https://api.bitbucket.org/2.0"
REPORT_ID = "agentic-review"
BATCH = 100
MARKER = "<!-- agentic-reviewer:report -->"
SEVERITY = {"critical": "CRITICAL", "high": "HIGH", "medium": "MEDIUM", "low": "LOW", "info": "LOW"}


def repo_path() -> str:
    workspace = os.environ.get("BITBUCKET_WORKSPACE") or os.environ["BITBUCKET_REPO_OWNER"]
    return f"repositories/{workspace}/{os.environ['BITBUCKET_REPO_SLUG']}"


def report_body(report: dict, result: dict) -> dict:
    found = report.get("findings", report.get("partial_findings", []))
    counts = {s: sum(f.get("severity") == s for f in found) for s in ("critical", "high", "medium", "low")}
    return {"title": "Agentic security review", "report_type": "SECURITY", "reporter": "agentic-reviewer",
            "result": "PASSED" if result["decision"] == "pass" else "FAILED",
            "details": render.clean("; ".join(result["failures"] or result["warnings"]) or "No blocking findings.",
                                    2000),
            "data": [{"title": "Status", "type": "TEXT", "value": str(report.get("status"))},
                     {"title": "Max severity", "type": "TEXT", "value": str(report.get("max_severity"))},
                     {"title": "Findings", "type": "NUMBER", "value": len(found)},
                     *({"title": s.capitalize(), "type": "NUMBER", "value": n} for s, n in counts.items())]}


def annotation_bodies(report: dict) -> list[dict]:
    found = report.get("findings", report.get("partial_findings", []))
    return [{"external_id": f"{REPORT_ID}-{f.get('id')}", "annotation_type": "VULNERABILITY",
             "severity": SEVERITY.get(f.get("severity"), "LOW"), "path": f["file"], "line": int(f.get("line") or 1),
             "summary": render.clean(f"{f.get('severity')}: {f.get('title')}", 450),
             "details": render.clean(f"{f.get('evidence', '')}. Fix: {f.get('recommendation', '')}", 2000)}
            for f in found if f.get("file")]


def publish_insights(commit: str, report: dict, result: dict, send=request) -> int:
    """PUT the report, then POST annotations in batches of BATCH. Returns the number of requests."""
    url = f"{INSIGHTS_API}/{repo_path()}/commit/{commit}/reports/{REPORT_ID}"
    send("PUT", url, {}, report_body(report, result), proxy=PROXY)
    notes = annotation_bodies(report)
    for start in range(0, len(notes), BATCH):
        send("POST", f"{url}/annotations", {}, notes[start:start + BATCH], proxy=PROXY)
    return 1 + -(-len(notes) // BATCH)


def upsert_comment(pr: str, body: str, token: str, send=request) -> str:
    auth = {"Authorization": f"Bearer {token}"}
    url = f"{API}/{repo_path()}/pullrequests/{pr}/comments"
    page = send("GET", f"{url}?pagelen=100", auth) or {}
    while True:
        for comment in page.get("values", []):
            if MARKER in ((comment.get("content") or {}).get("raw") or ""):
                send("PUT", f"{url}/{comment['id']}", auth, {"content": {"raw": f"{MARKER}\n{body}"}})
                return "updated"
        if not page.get("next"):
            break
        page = send("GET", page["next"], auth) or {}
    send("POST", url, auth, {"content": {"raw": f"{MARKER}\n{body}"}})
    return "created"


def publish(report: dict, ctx: dict, result: dict, send=request) -> list[str]:
    done = [f"code insights: {publish_insights(ctx['head'], report, result, send)} request(s)"]
    if ctx.get("pr"):
        token = os.environ.get("BITBUCKET_ACCESS_TOKEN", "")
        if not token:
            print("WARNING: BITBUCKET_ACCESS_TOKEN (a repository access token in a secured variable) "
                  "is not set: skipping the PR comment.", file=sys.stderr)
            done.append("comment skipped (no token)")
        else:
            body = render.render(report) + "\n" + gate_module.summary_md(result) + "\n"
            done.append(f"comment {upsert_comment(ctx['pr'], body, token, send)}")
    return done
