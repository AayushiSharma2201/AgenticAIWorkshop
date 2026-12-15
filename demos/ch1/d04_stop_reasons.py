"""Chapter 1, Topic 4: every way a run can end, and what the pipeline is told.

Offline: no API key needed (a scripted FakeClient plays the model).
Run: python -m demos.ch1.d04_stop_reasons

Watch for: only "submitted" produces status "complete" and exit code 0.
Every other stop reason is "incomplete", exits 2, and carries NO findings
key, so no pipeline can mistake a run that gave up for a clean review.
"""

from demos.ch1.common import banner, table, use_offline_model
from reviewer import llm
from reviewer.harness import Budget, Hooks, Registry, Tool, run_agent
from reviewer.run_review import to_output
from reviewer.schema import SUBMIT_SPEC, make_validator
from tests.fakes import FakeClient

FILES = {"app.py": "import os\nos.system(cmd)\n"}
FINDING = {"file": "app.py", "line": 2, "severity": "high", "category": "security",
           "title": "Command injection", "evidence": "os.system(cmd)",
           "recommendation": "Use a list of arguments.", "confidence": 0.9, "cwe": "CWE-78"}
GOOD = {"commit": "abc1234", "summary": "One issue.", "findings": [FINDING]}
BAD = {**GOOD, "findings": [{**FINDING, "severity": "urgent"}]}


def call(name, args):
    return {"text": "Plan: next step.", "tool_uses": [{"name": name, "input": args}]}


ECHO = call("echo", {"text": "same"})
SCENARIOS = [  # (what the scripted model does, budget)
    ("reads, then submits a valid report", [call("echo", {"text": "a"}), call("submit_report", GOOD)], Budget()),
    ("keeps reading, never submits", [call("echo", {"text": str(i)}) for i in range(5)], Budget(max_steps=2)),
    ("one huge call blows the token budget", [{**ECHO, "input_tokens": 200_000}], Budget()),
    ("repeats the identical call", [ECHO, ECHO, ECHO], Budget()),
    ("answers in prose, no tool call", ["Looks fine to me, ship it!"], Budget()),
    ("submits an invalid report twice", [call("submit_report", BAD)] * 2, Budget()),
]


def main() -> None:
    use_offline_model()
    rows = []
    for behaviour, script, budget in SCENARIOS:
        registry = Registry()
        registry.register(Tool("echo", "Echo text.", {"type": "object", "properties": {
            "text": {"type": "string"}}}, lambda text: f"echo: {text}"))
        llm.set_client(FakeClient(script))
        run = run_agent("system", "review abc1234", registry, SUBMIT_SPEC,
                        make_validator(FILES.get), budget, Hooks())
        output, code = to_output(run, "abc1234")
        findings = f"{len(output['findings'])} finding(s)" if "findings" in output else "absent"
        gate = "can be trusted" if code == 0 else "BLOCK: not reviewed"
        rows.append([behaviour, run.stop_reason, output["status"], code, findings, gate])
    llm.reset_client()

    banner("Topic 4: stop reasons -> what run_review reports to the pipeline")
    table(["model behaviour", "stop_reason", "status", "exit", "findings key", "merge gate"], rows)
    print("\n  Only 'submitted' is complete. Everything else fails closed.")


if __name__ == "__main__":
    main()
