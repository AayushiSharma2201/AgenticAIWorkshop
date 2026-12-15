"""Chapter 5 (supports the checker, Topics 46-53): the course's CWEs and a severity rubric.

A model asked "how severe is this?" gives a different answer each time. A
rubric makes severity a policy: start from the CWE's default, then apply
named factors the model reports as facts (is the route behind a login? is
special-category data involved? how hard is it to exploit?). Every factor
applied is recorded, so a human can see exactly why a finding is "critical".
"""

from __future__ import annotations

from dataclasses import dataclass

SEVERITIES = ["info", "low", "medium", "high", "critical"]


@dataclass(frozen=True)
class CWE:
    id: str
    name: str         # the official CWE title
    short: str        # an identifier for SARIF rule names
    severity: str     # default before the rubric
    description: str


CWES = {c.id: c for c in [
    CWE("CWE-89", "Improper Neutralization of Special Elements used in an SQL Command ('SQL Injection')",
        "SqlInjection", "high", "User input reaches an SQL statement without parameters."),
    CWE("CWE-22", "Improper Limitation of a Pathname to a Restricted Directory ('Path Traversal')",
        "PathTraversal", "high", "A user-supplied path can escape the intended directory."),
    CWE("CWE-502", "Deserialization of Untrusted Data", "UnsafeDeserialization", "critical",
        "Untrusted bytes are deserialised in a way that can run code."),
    CWE("CWE-798", "Use of Hard-coded Credentials", "HardcodedCredentials", "high",
        "A password, key or token is written into the source."),
    CWE("CWE-532", "Insertion of Sensitive Information into Log File", "SensitiveDataInLog", "medium",
        "Secrets or personal data are written to logs."),
    CWE("CWE-78", "Improper Neutralization of Special Elements used in an OS Command ('OS Command Injection')",
        "OsCommandInjection", "critical", "User input reaches a shell command."),
    CWE("CWE-306", "Missing Authentication for Critical Function", "MissingAuthentication", "high",
        "A function that needs a login can be used without one."),
    CWE("CWE-367", "Time-of-check Time-of-use (TOCTOU) Race Condition", "TimeOfCheckTimeOfUse", "medium",
        "A resource is checked, then used, and can change in between."),
    CWE("CWE-362", "Concurrent Execution using Shared Resource with Improper Synchronization ('Race Condition')",
        "RaceCondition", "high", "Concurrent requests read and write shared state without a lock or "
        "transaction, so updates are lost or limits are broken."),
    CWE("CWE-639", "Authorization Bypass Through User-Controlled Key", "AuthorizationBypassUserKey", "high",
        "A user can reach another user's records by changing an id the server does not check."),
    CWE("CWE-1427", "Improper Neutralization of Input Used for LLM Prompting", "LlmPromptInjection",
        "medium", "Untrusted input is put into a model prompt where it can act as instructions."),
]}

# Data flows from a source to a sink: findings in these classes must name both
# and the path between them, or they are guesses.
INJECTION_CLASS = {"CWE-89", "CWE-22", "CWE-78", "CWE-502", "CWE-1427"}


def shift(severity: str, steps: int) -> str:
    index = SEVERITIES.index(severity) + steps
    return SEVERITIES[max(1, min(index, len(SEVERITIES) - 1))]  # never below "low"


def rubric(cwe: str, requires_login: bool | None = None, special_category_data: bool = False,
           exploitability: str = "moderate") -> tuple[str, list[str]]:
    """Return (severity, factors applied). Unknown facts (None) change nothing."""
    severity, factors = CWES[cwe].severity, [f"{cwe} default: {CWES[cwe].severity}"]
    steps = 0
    if requires_login is False:
        steps += 1
        factors.append("reachable without login: +1")
    if special_category_data:
        steps += 1
        factors.append("special-category (health) data involved: +1")
    if exploitability == "hard":
        steps -= 1
        factors.append("hard to exploit (needs precise timing or local access): -1")
    result = shift(severity, steps)
    if steps:
        factors.append(f"result: {result}")
    return result, factors
