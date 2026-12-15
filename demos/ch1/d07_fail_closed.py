"""Chapter 1, Topics 4 and 13: a merge gate must fail closed.

Needs a real model: ANTHROPIC_API_KEY and REVIEW_MODEL in .env, and the
target repo built. Runs the reviewer on the pickle seed with --max-steps 2
and then 12 (up to 14 model calls).
Run: python -m demos.ch1.d07_fail_closed

Watch for: with 2 steps the run usually ends "incomplete" (max_steps). A
naive gate that reads output.get("findings", []) sees an empty list and lets
remote code execution merge. The fail-closed gate blocks anything that is not
"complete". (If the model happens to finish in 2 steps, both gates agree.)
"""

import json

from demos.ch1.common import banner, table
from reviewer import llm
from reviewer.run_review import review, to_output
from scripts.sha import load_key, sha_for

BLOCKING = {"critical", "high"}


def naive_gate(output: dict) -> str:
    bad = [f for f in output.get("findings", []) if f["severity"] in BLOCKING]
    return f"BLOCK ({len(bad)} critical/high)" if bad else "ALLOW"


def fail_closed_gate(output: dict, exit_code: int) -> str:
    if exit_code != 0 or output.get("status") != "complete":
        return f"BLOCK (review incomplete: {output.get('stop_reason')}; needs a human)"
    return naive_gate(output)


def main() -> None:
    llm.require_api_key()
    sha = sha_for("pickle", load_key())
    rows = []
    for steps in (2, 12):
        print(f"Reviewing the pickle seed ({sha[:7]}) with --max-steps {steps}...")
        output, code = to_output(review(sha, max_steps=steps), sha)
        banner(f"run_review output with --max-steps {steps} (exit code {code})")
        shown = {**output, "findings": [f"{f['severity']} {f['file']}:{f['line']} {f['title']}"
                                        for f in output["findings"]]} if "findings" in output else output
        print(json.dumps(shown, indent=2))
        rows.append([steps, output["status"], code, naive_gate(output), fail_closed_gate(output, code)])

    banner("Topics 4 and 13: what a merge gate concludes")
    table(["max steps", "status", "exit", "naive gate (findings or [])", "fail-closed gate"], rows)


if __name__ == "__main__":
    main()
