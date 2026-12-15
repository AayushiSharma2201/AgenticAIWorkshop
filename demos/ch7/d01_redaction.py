"""Chapter 7, Topics 61-62: what each detector finds in a diff, and what the model gets. Offline.

Run: python -m demos.ch7.d01_redaction

The diff adds a test fixture holding a (fake) patient record and a settings
file holding (fake) API keys: exactly what a reviewer must read and a model
provider must never receive. Shown in turn: the raw diff, Presidio's spans,
OpenMed's spans (only if openmed[hf] is installed; REDACT_OPENMED=0 skips
it), the merged result with placeholders, and the fixture redacted as
Python, which still parses.

Watch for:
- Detectors overlap and disagree: Presidio's phone and its NHS-number check
  both fire on one number, OpenMed sees the date of birth Presidio skips.
  Merging keeps the longer span, so each value gets one placeholder.
- spaCy's NER is context-dependent: a name it finds in a sentence it can
  miss in a bare data tuple. The record rule (a quoted name next to an
  e-mail, phone or patient ref) is the backstop.
- The same person gets the same placeholder everywhere in this run, and a
  different one next run: placeholders are keyed per review.
- In the Python view only strings and comments change; names in code
  (PATIENTS, settings keys) stay, so the reviewer can still follow the code.
"""

import ast
import difflib
import importlib.util
import os

from demos.ch1.common import banner
from reviewer import redact_detectors as detectors
from reviewer.redact import Redactor

FIXTURE = '''# Fixture for the export tests. Owner: Dana Whitfield (dana.whitfield@example.test)
PATIENTS = [
    ("Maria Ortega", "CLN-208311", "1979-02-14", "maria.ortega@example.test", "+1 415 555 0199"),
]
NOTE = "Maria Ortega reports chest pain; follow up with Dr. Samuel Price on 415-555-0142."
'''
SETTINGS = '''PAYMENTS_KEY = "sk_live_FAKE_DEMO_ONLY_4c9e1a7b"
WEBHOOK_SECRET = "whsec_Fk7f3K9pQ2mX8vL4nR6tY1zW5"
TIMEOUT_SECONDS = 30
'''


def diff_of(path: str, text: str) -> str:
    return "".join(difflib.unified_diff([], text.splitlines(True), "/dev/null", f"b/{path}"))


def show(spans, text) -> None:
    for start, end, kind, score in spans:
        print(f"  {kind:<11} {score:4.2f}  {text[start:end]!r}")
    if not spans:
        print("  (nothing)")


def openmed_available() -> bool:
    if os.environ.get("REDACT_OPENMED") == "0":
        return False
    return bool(importlib.util.find_spec("openmed") and importlib.util.find_spec("transformers"))


def main() -> None:
    diff = diff_of("tests/fixtures/patients.py", FIXTURE) + diff_of("settings.py", SETTINGS)
    banner("1. The raw diff (what must never reach the model provider)")
    print(diff)

    banner("2. Presidio, with the course's recognisers (patient refs, API keys, test e-mails)")
    show(sorted(detectors.presidio(diff)), diff)
    print("\n  Record rule (quoted names next to an e-mail, phone or patient ref):")
    show(detectors.record_names(diff), diff)

    use_openmed = openmed_available()
    banner("3. OpenMed (local model)")
    if use_openmed:
        show(sorted(detectors.openmed(diff)), diff)
    else:
        print('  Skipped: pip install "openmed[hf]" to run it (first run downloads the model).')

    banner("4. Merged and redacted: what the model actually receives")
    redactor = Redactor(use_openmed=use_openmed)
    print(redactor.redact(diff, "text"))

    banner("5. The fixture redacted as Python: only strings and comments change")
    clean = redactor.redact(FIXTURE, "python")
    print(clean)
    ast.parse(clean)
    print("  still parses: yes")


if __name__ == "__main__":
    main()
