"""Chapter 8, Topic 75: erase one subject's data from the trace file and finding memory.

Offline, but needs the pgvector container and DATABASE_URL
(deploy/pgvector/README.md). Uses its own span file and subject registry
under work/, never your real ones, and does not touch Langfuse.
Run: python -m demos.ch8.d03_erasure

Writes two traces (one tagged with the subject, one not) and finding_memory
rows for the subject and for someone else, then runs
scripts/erase_subject.py --tag and checks both stores again.

Watch for: only the tagged trace and the subject's rows go; the other
trace and the other subject's rows stay.
"""

import json
import os
import sys

from demos.ch1.common import banner
from reviewer.tools import REPO_ROOT

WORK = REPO_ROOT / "work"
SPANS, REGISTRY = WORK / "ch8_erasure_spans.jsonl", WORK / "ch8_erasure_subjects.jsonl"
os.environ.update(TRACE_FILE=str(SPANS), SUBJECTS_FILE=str(REGISTRY), LANGFUSE_HOST="")

from reviewer import subjects, telemetry  # noqa: E402  (after the env: they read it)
from reviewer.kb import db, memory  # noqa: E402
from scripts import erase_subject  # noqa: E402

TAG, OTHER = "TICKET-4711", "TICKET-0815"


def count_spans(tag: str) -> int:
    if not SPANS.exists():
        return 0
    traces = {json.loads(line)["trace_id"] for line in SPANS.read_text().splitlines()
              if (json.loads(line)["attributes"] or {}).get("subject.tag") == tag}
    return sum(json.loads(line)["trace_id"] in traces for line in SPANS.read_text().splitlines())


def state() -> None:
    for tag in (TAG, OTHER):
        print(f"  {tag}: {count_spans(tag)} span(s) in {SPANS.name}, "
              f"{memory.count(tag)} finding_memory row(s)")


def main() -> int:
    if not db.available():
        print("Needs the pgvector container and DATABASE_URL: see deploy/pgvector/README.md.", file=sys.stderr)
        return 1
    for path in (SPANS, REGISTRY):
        path.unlink(missing_ok=True)
    for tag in (TAG, OTHER):  # a clean start if the demo ran before
        memory.erase(tag)
    telemetry.use_exporters()

    for tag in (TAG, OTHER):  # one review-shaped trace per subject
        with telemetry.span("review", {"review.commit": "abc1234", **subjects.attributes(tag)}):
            subjects.record(tag, "trace", telemetry.current_trace_id())
            with telemetry.span("specialist compliance"):
                with telemetry.span("chat demo-model"):
                    pass
    telemetry.flush()
    memory.remember(TAG, ["Diagnosis of patient CLN-104233 written to the app log",
                          "Patient CLN-104233's e-mail sent to the analytics endpoint"])
    memory.remember(OTHER, ["Session token logged on login failure"])
    banner("1. Before erasure")
    state()

    banner(f"2. python -m scripts.erase_subject --tag {TAG}")
    code = erase_subject.main(["--tag", TAG])

    banner("3. After erasure")
    state()
    gone = count_spans(TAG) == 0 and memory.count(TAG) == 0
    kept = count_spans(OTHER) > 0 and memory.count(OTHER) > 0
    print(f"\n  {TAG} erased: {'yes' if gone else 'NO'};  {OTHER} untouched: {'yes' if kept else 'NO'};"
          f"  erase_subject exit code {code}")
    memory.erase(OTHER)  # leave the demo table empty
    return 0 if gone and kept and code == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
