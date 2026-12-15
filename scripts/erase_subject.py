"""Chapter 8, Topic 75: erase everything stored for one subject tag, in every store, and check.

    python -m scripts.erase_subject --tag TICKET-4711 [--dry-run]

Stores, in order:
- spans:    work/spans.jsonl (TRACE_FILE). Whole traces go: every span of a
            trace whose root carries subject.tag, or whose ID the registry holds.
- langfuse: those trace IDs, through DELETE /api/public/traces (Langfuse v4).
            Langfuse deletes asynchronously, so a trace still readable right
            after is reported as pending, not as failed.
- memory:   rows of the pgvector table finding_memory with that subject_tag.
- temporal: workflow IDs recorded against the tag (reviewer/subjects.py),
            with `temporal workflow delete`; without the CLI, the commands to run.
Then the tag's lines leave work/subjects.jsonl. Each store is verified after
deleting, and the report says what was found, deleted and still remains.
Exit 0 only when every configured store verifies clean.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from reviewer import subjects
from reviewer.kb import db, memory
from reviewer.tools import REPO_ROOT
from scripts import langfuse_api


def span_file() -> Path:  # the same default as reviewer/telemetry.py
    return Path(os.environ.get("TRACE_FILE") or REPO_ROOT / "work" / "spans.jsonl")


def tagged(record: dict, tag: str) -> bool:
    attrs = record.get("attributes") or {}
    return attrs.get("subject.tag") == tag or f"subject:{tag}" in (attrs.get("langfuse.trace.tags") or [])


def trace_ids(tag: str) -> set[str]:
    path, found = span_file(), set(subjects.refs(tag, "trace"))
    if path.exists():
        for line in path.read_text().splitlines():
            record = json.loads(line) if line.strip() else {}
            if tagged(record, tag):
                found.add(record["trace_id"])
    return found


def erase_spans(tag: str, traces: set[str], dry: bool) -> dict:
    path = span_file()
    if not path.exists():
        return {"store": "spans", "found": 0, "deleted": 0, "remaining": 0, "note": f"{path} absent"}
    lines = [line for line in path.read_text().splitlines() if line.strip()]
    gone = [line for line in lines if json.loads(line)["trace_id"] in traces or tagged(json.loads(line), tag)]
    if not dry and gone:
        tmp = path.with_suffix(".erasing")
        tmp.write_text("".join(line + "\n" for line in lines if line not in gone))
        os.replace(tmp, path)  # all or nothing: never a half-written trace file
    remaining = sum(1 for line in path.read_text().splitlines()
                    if line.strip() and (json.loads(line)["trace_id"] in traces or tagged(json.loads(line), tag)))
    return {"store": "spans", "found": len(gone), "deleted": 0 if dry else len(gone), "remaining": remaining}


def erase_langfuse(traces: set[str], dry: bool) -> dict:
    if not langfuse_api.configured():
        return {"store": "langfuse", "skipped": "LANGFUSE_* not set"}
    if traces and not dry:
        langfuse_api.call("DELETE", "/api/public/traces", body={"traceIds": sorted(traces)})
    left = [t for t in sorted(traces) if langfuse_api.call("GET", "/api/public/v2/observations",
                                                            {"traceId": t, "limit": 1}).get("data")]
    note = "deletion is asynchronous: re-run with --dry-run later to confirm" if left and not dry else ""
    return {"store": "langfuse", "found": len(traces), "deleted": 0 if dry else len(traces),
            "remaining": len(left), "pending": bool(note), "note": note}


def erase_memory(tag: str, dry: bool) -> dict:
    try:
        found = memory.count(tag)
        deleted = 0 if dry else memory.erase(tag)
        return {"store": "memory", "found": found, "deleted": deleted, "remaining": memory.count(tag)}
    except db.NoDatabase as exc:
        return {"store": "memory", "skipped": str(exc).split(".")[0]}


def temporal(*args: str) -> subprocess.CompletedProcess:
    address = ["--address", os.environ.get("TEMPORAL_ADDRESS", "localhost:7233")]
    namespace = ["--namespace", os.environ.get("TEMPORAL_NAMESPACE", "default")]
    return subprocess.run(["temporal", "workflow", *args, *address, *namespace],
                          capture_output=True, text=True, timeout=60, check=False)


def erase_temporal(tag: str, dry: bool) -> dict:
    ids = subjects.refs(tag, "workflow")
    if not ids:
        return {"store": "temporal", "found": 0, "deleted": 0, "remaining": 0}
    if not shutil.which("temporal"):
        steps = [f"temporal workflow delete --workflow-id {i}" for i in ids]
        return {"store": "temporal", "found": len(ids), "deleted": 0, "remaining": len(ids),
                "manual": steps, "note": "temporal CLI not found: run these, then this script again"}
    deleted = sum(temporal("delete", "--workflow-id", i).returncode == 0 for i in ids) if not dry else 0
    left = [i for i in ids if temporal("describe", "--workflow-id", i).returncode == 0]
    return {"store": "temporal", "found": len(ids), "deleted": deleted, "remaining": len(left),
            "pending": bool(left and not dry)}


def erase(tag: str, dry: bool = False) -> list[dict]:
    subjects.check(tag)
    traces = trace_ids(tag)  # read before the span file loses them
    report = [erase_spans(tag, traces, dry), erase_langfuse(traces, dry), erase_memory(tag, dry),
              erase_temporal(tag, dry)]
    clean = all(r.get("remaining", 0) == 0 for r in report)
    if clean and not dry:
        report.append({"store": "registry", "found": len(subjects.refs(tag, "trace")) +
                       len(subjects.refs(tag, "workflow")), "deleted": subjects.forget(tag), "remaining": 0})
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Erase all stored data for one subject tag.")
    parser.add_argument("--tag", required=True, type=subjects.check)
    parser.add_argument("--dry-run", action="store_true", help="find and verify only; delete nothing")
    args = parser.parse_args(argv)
    report = erase(args.tag, args.dry_run)
    print(f"Erasure report for subject tag {args.tag}{' (dry run)' if args.dry_run else ''}:")
    for r in report:
        if "skipped" in r:
            print(f"  {r['store']:9} skipped: {r['skipped']}")
            continue
        state = "OK" if r["remaining"] == 0 else ("PENDING" if r.get("pending") else "REMAINS")
        print(f"  {r['store']:9} found {r['found']:3}  deleted {r['deleted']:3}  remaining {r['remaining']:3}  {state}"
              + (f"  ({r['note']})" if r.get("note") else ""))
        for step in r.get("manual", []):
            print(f"      {step}")
    return 0 if all(r.get("remaining", 0) == 0 for r in report) else 1


if __name__ == "__main__":
    sys.exit(main())
