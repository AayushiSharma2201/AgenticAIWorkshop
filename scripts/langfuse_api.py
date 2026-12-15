"""Chapter 6, Topics 57-58: the few Langfuse public-API calls the course uses.

Plain HTTP with Basic auth (public key : secret key), no SDK:
- GET  /api/public/projects          the project id, for trace URLs
- GET  /api/public/v2/observations   spans read back (cost_report --from-langfuse; v1 is retired)
- POST /api/public/scores            human feedback on a trace (demos/ch6/d01_feedback)

We look traces up by the 32-hex OTel trace id from work/spans.jsonl. The
feedback demo reads the trace back by that id before scoring it, so a
mismatch would show up there rather than as a score on nothing.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv

load_dotenv()


def configured() -> bool:
    return all(os.environ.get(v, "").strip() for v in
               ("LANGFUSE_HOST", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"))


def host() -> str:
    return os.environ["LANGFUSE_HOST"].strip().rstrip("/")


def call(method: str, path: str, params: dict | None = None, body: object = None) -> object:
    token = base64.b64encode(f"{os.environ['LANGFUSE_PUBLIC_KEY'].strip()}:"
                             f"{os.environ['LANGFUSE_SECRET_KEY'].strip()}".encode()).decode()
    url = host() + path + ("?" + urllib.parse.urlencode(params) if params else "")
    request = urllib.request.Request(url, method=method, headers={
        "Authorization": f"Basic {token}", "Content-Type": "application/json"},
        data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(request, timeout=30) as response:
        text = response.read().decode()
    return json.loads(text) if text else {}


def project_id() -> str:
    return call("GET", "/api/public/projects")["data"][0]["id"]


def trace_url(trace_id: str) -> str:
    return f"{host()}/project/{project_id()}/traces/{trace_id}"


def observations(since: datetime, until: datetime, trace_id: str | None = None) -> list[dict]:
    """Every observation that started in [since, until), following the cursor."""
    params = {"fromStartTime": since.isoformat(), "toStartTime": until.isoformat(), "limit": 1000,
              "fields": "core,basic,metadata,model,usage"}
    if trace_id:
        params["traceId"] = trace_id
    found = []
    while True:
        page = call("GET", "/api/public/v2/observations", params)
        found += page.get("data", [])
        cursor = (page.get("meta") or {}).get("cursor")
        if not cursor:  # an empty page can still carry a cursor, so only this ends it
            return found
        params["cursor"] = cursor


def create_score(trace_id: str, name: str, value: float, comment: str, score_id: str,
                 data_type: str = "BOOLEAN", metadata: dict | None = None) -> object:
    """One score on a trace. Re-sending the same id (same day) overwrites, never duplicates."""
    return call("POST", "/api/public/scores", body=[{
        "id": score_id, "traceId": trace_id, "name": name, "value": value, "dataType": data_type,
        "comment": comment, "metadata": metadata or {}}])


def flatten(value: dict, prefix: str = "") -> dict:
    """{"specialist": {"name": "x"}} -> {"specialist.name": "x"}; flat dicts pass through."""
    out = {}
    for key, item in value.items():
        if isinstance(item, dict):
            out.update(flatten(item, f"{prefix}{key}."))
        else:
            out[f"{prefix}{key}"] = item
    return out


def spans_since(since: datetime) -> list[dict]:
    """Observations in the shape of work/spans.jsonl lines. Unmapped OTel attributes
    come back under metadata.attributes; model and token usage get their own fields."""
    spans = []
    for o in observations(since, datetime.now(timezone.utc) + timedelta(minutes=1)):
        attrs = flatten((o.get("metadata") or {}).get("attributes") or {})
        usage = o.get("usageDetails") or {}
        if o.get("model"):
            attrs.setdefault("gen_ai.request.model", o["model"])
            attrs.setdefault("gen_ai.usage.input_tokens", usage.get("input", 0))
            attrs.setdefault("gen_ai.usage.output_tokens", usage.get("output", 0))
        spans.append({"trace_id": o["traceId"], "span_id": o["id"], "parent_id": o.get("parentObservationId"),
                      "name": o.get("name") or "", "start": o["startTime"],
                      "end": o.get("endTime") or o["startTime"], "attributes": attrs})
    return spans
