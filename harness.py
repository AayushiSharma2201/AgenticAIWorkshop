"""Review one Python file: local checks plus the model, contracts on the reply.

    python harness.py examples/vulnerable.py
    python harness.py examples/vulnerable.py --no-model
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

from checks import scan
from llm import LLMError, chat
from parsing import parse_llm_response
from registry import Invoker
from schemas import ContractError, FunctionInput, VulnerabilityOutput


@dataclass(frozen=True)
class Review:
    findings: tuple[VulnerabilityOutput, ...]
    model_error: str | None = None


def review_file(path: Path | str, use_model: bool = True) -> Review:
    path = Path(path).resolve()
    text = Invoker(path.parent).invoke("read_file", {"path": path.name})["text"]
    lines = text.splitlines() or [""]
    function = FunctionInput("\n".join(lines), tuple(range(1, len(lines) + 1)))
    findings = list(scan(text))
    error = None
    if use_model:
        try:
            findings.extend(_from_model(function))
        except (ContractError, LLMError) as exc:
            error = str(exc)
    return Review(tuple(_merge(findings)), error)


def _from_model(function: FunctionInput) -> list[VulnerabilityOutput]:
    prompt = (
        "Review this code. Reply with only the JSON object from the system prompt.\n\n"
        + function.json_block()
    )
    last: ContractError | None = None
    for _ in range(2):
        reply = chat(prompt, max_tokens=1500, timeout=60)
        try:
            return parse_llm_response(reply.text, function)
        except ContractError as exc:
            last = exc
            prompt = (
                function.json_block()
                + "\n\nThe previous reply was rejected:\n"
                + "\n".join(exc.problems)
                + "\nReply with only corrected JSON."
            )
    assert last is not None
    raise last


def _merge(findings: list[VulnerabilityOutput]) -> list[VulnerabilityOutput]:
    seen: set[tuple[str, tuple[int, ...]]] = set()
    out: list[VulnerabilityOutput] = []
    for finding in findings:
        key = (finding.vulnerability, finding.line_numbers)
        if key not in seen:
            seen.add(key)
            out.append(finding)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="List vulnerabilities in a Python file.")
    parser.add_argument("path")
    parser.add_argument("--no-model", action="store_true")
    args = parser.parse_args()
    review = review_file(args.path, use_model=not args.no_model)
    for finding in review.findings:
        lines = ", ".join(str(number) for number in finding.line_numbers)
        print(f"{finding.vulnerability}  lines {lines}  {finding.name}")
    if review.model_error:
        print(f"model: {review.model_error}", file=sys.stderr)
    if not review.findings:
        print("No findings.")


if __name__ == "__main__":
    main()
