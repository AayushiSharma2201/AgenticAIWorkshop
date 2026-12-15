"""Chapter 8, Topic 70: a compliance finding may cite only controls it was shown.

Offline: a scripted FakeClient plays the model and an in-memory knowledge
base (tests/fakes.FakeKB, built from kb/sources) stands in for pgvector.
Run: python -m demos.ch8.d02_citation_check

Watch for: the model searches the internal policy, then cites GDPR Art. 9
(real, in the knowledge base, but never returned to it) and HIPAA
164.308(a)(1) (real-looking, not in the knowledge base). Both are rejected,
by name. The repair cites INTERNAL LOG-1, which the search returned, and
passes.
"""

from demos.ch1.common import banner, use_offline_model
from reviewer import llm
from reviewer.harness import Budget, Hooks, Registry, run_agent
from reviewer.kb import cite, retrieve
from reviewer.schema import SUBMIT_SPEC, make_validator
from reviewer.tools import REPO_ROOT
from tests.fakes import FakeClient, FakeKB

APP = ('def show(patient):\n'
       '    log.info("patient %s diagnosis=%s", patient.id, patient.diagnosis)\n')
FINDING = {"file": "app.py", "line": 2, "severity": "high", "category": "compliance",
           "title": "Diagnosis written to application logs",
           "evidence": 'log.info("patient %s diagnosis=%s", patient.id, patient.diagnosis)',
           "recommendation": "Log the record ID only.", "confidence": 0.9, "cwe": "CWE-532"}
INVENTED = [{"framework": "GDPR", "id": "Art. 9"}, {"framework": "HIPAA", "id": "164.308(a)(1)"}]
RETRIEVED = [{"framework": "INTERNAL", "id": "LOG-1"}]


def turn(name, args, text):
    return {"text": text, "tool_uses": [{"name": name, "input": args}]}


def submit(controls):
    return turn("submit_report", {"commit": "abc1234", "summary": "One problem.",
                                  "findings": [{**FINDING, "controls": controls}]}, "Submitting.")


def main() -> None:
    use_offline_model()
    retrieve.set_backend(FakeKB.from_sources(REPO_ROOT / "kb" / "sources"))
    client = FakeClient([turn("search_controls", {"query": "health data diagnosis in logs",
                                                  "framework": "INTERNAL", "k": 3}, "Find the policy."),
                         submit(INVENTED), submit(RETRIEVED)])
    llm.set_client(client)
    retrieved: set = set()
    registry = Registry()
    registry.register(retrieve.make_search_tool(retrieved))
    validate = cite.require_controls(make_validator({"app.py": APP}.get), retrieved)
    run = run_agent("system", "review abc1234", registry, SUBMIT_SPEC, validate, Budget(), Hooks())
    llm.reset_client()
    retrieve.set_backend(None)

    banner("1. search_controls returned (and recorded in the run's retrieved set)")
    for framework, control_id in sorted(retrieved):
        print(f"  {framework} {control_id}")
    banner("2. First report cites: " + ", ".join(f"{c['framework']} {c['id']}" for c in INVENTED))
    rejection = client.requests[2]["messages"][-1]["content"][0]["content"]
    for part in rejection.removeprefix("ERROR: report rejected: ").split(". Fix")[0].split("; "):
        print(f"  REJECTED  {part}")
    banner("3. Repair cites: INTERNAL LOG-1")
    print(f"  stop_reason = {run.stop_reason}; controls = {run.report['findings'][0]['controls']}")


if __name__ == "__main__":
    main()
