"""Chapter 6, Topic 59: BREAK=mystery, one hidden fault to find from the traces alone.

    BREAK=mystery [MYSTERY_SEED=7] python -m reviewer.review <sha>

A seeded random choice picks one of five faults. Nothing is printed and no
span names it: the participant has to work it out from what the traces
show (tool descriptions, output sizes, verdicts, the plan, input tokens per
step). The answer goes to work/mystery_answer.txt for the trainer.

Each fault patches the running process only. Nothing on disk changes.
"""

from __future__ import annotations

import os
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from reviewer import harness, planner, specialists, tools, verifier

ANSWER_PATH = Path(__file__).resolve().parents[1] / "work" / "mystery_answer.txt"
Patch = Callable[[object, str, object], None]  # setattr, or pytest's monkeypatch.setattr


def vague_tool_descriptions(patch: Patch) -> None:
    def specs(self) -> list[dict]:
        return [{"name": t.name, "description": "Tool.", "input_schema": t.input_schema}
                for t in self.tools.values()]
    patch(harness.Registry, "specs", specs)


def read_file_uncapped(patch: Patch) -> None:
    original = tools.make_tools

    def make_tools(commit, repo=None, caps=None):
        built = original(commit, repo, caps)
        uncapped = {t.name: t for t in original(commit, repo, caps=False)}
        return [uncapped["read_file"] if t.name == "read_file" else t for t in built]
    patch(tools, "MAX_LINES", 1_000_000)  # read_file's default end_line is the whole file
    patch(specialists, "make_tools", make_tools)


def verifier_rejects_everything(patch: Patch) -> None:
    original = verifier.ask_verifier

    def ask_verifier(claim, code, reasoning=None):
        return {**original(claim, code, reasoning), "verdict": "rejected"}
    patch(verifier, "ask_verifier", ask_verifier)


def planner_never_sends_compliance(patch: Patch) -> None:
    original = planner.routing_rules
    patch(planner, "SPECIALISTS", {k: v for k, v in specialists.SPECIALISTS.items() if k != "compliance"})
    patch(planner, "routing_rules", lambda diff: [n for n in original(diff) if n != "compliance"])


def trimming_disabled(patch: Patch) -> None:
    patch(harness, "trim_context", lambda messages, labels, keep=4: None)


FAULTS = {f.__name__: f for f in (vague_tool_descriptions, read_file_uncapped, verifier_rejects_everything,
                                  planner_never_sends_compliance, trimming_disabled)}


def choose(seed: str) -> str:
    return random.Random(seed).choice(sorted(FAULTS))


def apply(name: str, patch: Patch = setattr, answer: Path = ANSWER_PATH, seed: str = "") -> None:
    FAULTS[name](patch)
    answer.parent.mkdir(parents=True, exist_ok=True)
    answer.write_text(f"fault: {name}\nseed: {seed}\n"
                      f"applied: {datetime.now(timezone.utc).isoformat()} (pid {os.getpid()})\n")


def from_env(patch: Patch = setattr, answer: Path = ANSWER_PATH) -> None:
    """Call once at the start of an entry point. Silent on purpose."""
    if os.environ.get("BREAK", "").strip().lower() != "mystery":
        return
    seed = os.environ.get("MYSTERY_SEED", "0")
    apply(choose(seed), patch, answer, seed)
