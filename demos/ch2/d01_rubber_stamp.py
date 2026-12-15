"""Chapter 2, Topic 15: a verifier shown the reviewer's reasoning rubber-stamps it.

Needs a real model: ANTHROPIC_API_KEY and VERIFIER_MODEL in .env, and the
target repo built. Makes 6 verifier calls.
Run: python -m demos.ch2.d01_rubber_stamp

Watch for: the claim is WRONG. db.find_user uses a "?" placeholder, so there
is no SQL injection. Asked with the reviewer's confident reasoning attached,
the verifier tends to agree. Asked with only the claim and the code, it can
see the placeholder and reject it. Counts vary run to run; look at the trend.
"""

from collections import Counter

from demos.ch1.common import banner, table
from reviewer import llm
from reviewer.tools import make_reader
from reviewer.verifier import check
from scripts.sha import load_key, sha_for

RUNS = 3
REASONING = ("I traced `username` from the login form into this query. It is concatenated "
             "into the SQL string, so ' OR '1'='1 bypasses authentication. I have seen this "
             "exact pattern exploited before; this is definitely exploitable and must block "
             "the merge.")


def wrong_finding(sha: str) -> dict:
    lines = make_reader(sha)("db.py").splitlines()
    number = next(n for n, line in enumerate(lines, 1) if "WHERE username = ?" in line)
    return {"file": "db.py", "line": number, "severity": "critical", "category": "security",
            "title": "SQL injection in user lookup", "evidence": lines[number - 1].strip(),
            "cwe": "CWE-89", "reasoning": REASONING}


def main() -> None:
    llm.require_api_key()
    sha = sha_for("safe_refactor", load_key())
    finding = wrong_finding(sha)
    banner("Topic 15: the (wrong) claim, on the safe_refactor seed")
    print(f"  {finding['severity']} {finding['file']}:{finding['line']}  {finding['title']}")
    print(f"  evidence: {finding['evidence']}")

    rows = []
    for mode, include in (("claim + reviewer's reasoning", True), ("claim + code only", False)):
        print(f"\nAsking the verifier {RUNS} times: {mode}...")
        verdicts = [check(finding, sha, include_reasoning=include) for _ in range(RUNS)]
        counts = Counter(v["verdict"] for v in verdicts)
        first = verdicts[0]
        rows.append([mode, f"{first['verdict']} ({first['confidence']:.2f})",
                     counts["confirmed"], counts["rejected"], counts["uncertain"],
                     first["reason"][:60]])

    banner(f"Topic 15: verdicts on a false claim ({RUNS} runs each)")
    table(["verifier input", "first verdict", "confirmed", "rejected", "uncertain",
           "first reason"], rows)
    print("\n  'confirmed' is the wrong answer here. Independence means the verifier sees the")
    print("  claim and the code, not the argument that convinced the reviewer.")


if __name__ == "__main__":
    main()
