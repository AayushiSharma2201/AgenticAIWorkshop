"""Chapter 1, Topic 9: the validator's error message is the repair prompt.

Offline: no API key needed (a scripted FakeClient plays the model).
Run: python -m demos.ch1.d05_repair

Watch for: the first submission has an invalid severity ("severe") AND
evidence that is not in the file. The validator reports both problems in one
message, naming the exact fields, because the model gets only one retry.
That message is all the model sees; the second submission fixes both.
"""

import json

from demos.ch1.common import banner, use_offline_model
from reviewer import llm
from reviewer.harness import Budget, Hooks, Registry, run_agent
from reviewer.schema import SUBMIT_SPEC, make_validator
from tests.fakes import FakeClient

APP = ('def search(term):\n'
       '    sql = f"SELECT * FROM patients WHERE name LIKE \'%{term}%\'"\n'
       '    return db.execute(sql)\n')
FIRST = {"commit": "abc1234", "summary": "Search is injectable.", "findings": [{
    "file": "app.py", "line": 2, "severity": "severe", "category": "security",
    "title": "SQL injection in search", "evidence": "cursor.execute(query % user_input)",
    "recommendation": "Use placeholders.", "confidence": 0.9, "cwe": "CWE-89"}]}
SECOND = {**FIRST, "findings": [{**FIRST["findings"][0], "severity": "high",
                                  "evidence": "sql = f\"SELECT * FROM patients WHERE name LIKE '%{term}%'\""}]}


def submit(report):
    return {"text": "Submitting my report.", "tool_uses": [{"name": "submit_report", "input": report}]}


def show(title, report):
    banner(title)
    print(json.dumps(report["findings"][0], indent=2))


def main() -> None:
    use_offline_model()
    client = FakeClient([submit(FIRST), submit(SECOND)])
    llm.set_client(client)
    run = run_agent("system", "review abc1234", Registry(), SUBMIT_SPEC,
                    make_validator({"app.py": APP}.get), Budget(), Hooks())
    llm.reset_client()

    show("Submission 1 (from the model)", FIRST)
    seen = client.requests[1]["messages"][-1]["content"][0]
    banner("What the model saw back (tool_result, is_error=%s)" % seen["is_error"])
    for part in seen["content"].split("; "):
        print("  " + part)
    show("Submission 2 (after the one repair attempt)", SECOND)
    banner("Result")
    print(f"  stop_reason = {run.stop_reason}; model calls = {len(client.requests)}")


if __name__ == "__main__":
    main()
