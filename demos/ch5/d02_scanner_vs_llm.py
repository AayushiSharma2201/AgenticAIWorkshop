"""Chapter 5, Topics 46-51: Bandit alone vs the checker, without and with signals.

NEEDS A REAL MODEL: ANTHROPIC_API_KEY and REVIEW_MODEL. Runs the checker
twice per seed (about 26 runs), so it costs real tokens. Narrow it with
  python -m demos.ch5.d02_scanner_vs_llm sqli,booking_race,idor

Run: python -m demos.ch5.d02_scanner_vs_llm

For every seed, three reviewers, scored against the answer key's security
findings (found / missed / false positives):
- Bandit alone: every Bandit hit on the lines the commit touched;
- the checker without scanner signals (context pack only);
- the checker with signals.

Watch for:
- Bandit finds what has a syntactic shape (pickle.loads, shell=True,
  f-string SQL) and nothing that needs meaning: the races, the IDOR, the
  removed login check.
- Bandit also reports hits that are not problems here (false positives).
- Signals help the checker most where the shape is obvious; they cannot
  help where no scanner has a rule. That is the checker's own job.
"""

import sys

from demos.ch1.common import banner, table, target_and_key
from reviewer import llm
from reviewer.signals import collect_signals
from reviewer.specialists import RunOptions, run_specialist
from scripts.score import score


def counts(findings: list[dict], expected: list[dict]) -> tuple[str, list[int]]:
    result = score(findings, expected)
    numbers = [len(result["found"]), len(result["missed"]), len(result["unexpected"])]
    return "{}/{}/{}".format(*numbers), numbers


def checker_findings(sha: str, repo, signals: bool) -> list[dict]:
    result = run_specialist("security", sha, "", options=RunOptions(repo=repo, signals=signals))
    return result["report"]["findings"] if result["report"] else []


def main() -> None:
    llm.require_api_key()
    repo, key = target_and_key()
    wanted = set(sys.argv[1].split(",")) if len(sys.argv) > 1 else None
    rows, totals = [], [[0, 0, 0] for _ in range(3)]
    for entry in key:
        if wanted and entry["id"] not in wanted:
            continue
        print(f"  checking {entry['id']} ...", file=sys.stderr)
        expected = [e for e in entry["expected"] if e["category"] == "security"]
        bandit = [s for s in collect_signals(entry["sha"], repo) if s["tool"] == "bandit"]
        cells = []
        for i, found in enumerate([bandit, checker_findings(entry["sha"], repo, False),
                                   checker_findings(entry["sha"], repo, True)]):
            text, numbers = counts(found, expected)
            totals[i] = [a + b for a, b in zip(totals[i], numbers)]
            cells.append(text)
        rows.append([entry["id"], len(expected), *cells])
    rows.append(["TOTAL", sum(r[1] for r in rows), *("{}/{}/{}".format(*t) for t in totals)])

    banner("found / missed / false positives, per seed (security findings only)")
    table(["seed", "expected", "Bandit alone", "checker, no signals", "checker + signals"], rows)


if __name__ == "__main__":
    main()
