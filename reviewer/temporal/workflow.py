"""Chapter 3, Topics 27, 28, 31 and 34: the review as a durable Temporal workflow.

Workflow code must be deterministic: on replay Temporal re-runs it against
the recorded history and expects the same decisions. So no clock, no
randomness and no I/O here (use workflow.now() for time); all of that lives
in activities, whose results come back from the history on replay.

Chapter 6, Topic 56: no spans are created here (a span reads the clock and
exports over the network). The trace context is copied from the request
into each activity's input as plain data; the activities open the spans.
Chapter 7: the redaction key travels the same way.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

# Topic 28: activities import the SDK, git and the clock. Passing them
# through keeps the workflow sandbox from re-importing them per run.
with workflow.unsafe.imports_passed_through():
    from reviewer.temporal.activities import (
        Approval, ReviewRequest, SpecialistTask, VerifyTask,
        plan_activity, specialist_activity, verify_and_merge_activity,
    )

TASK_QUEUE = "code-review"
BLOCKING = ("high", "critical")
DECISIONS = ("block", "accept_risk")

# Topic 30: exponential backoff (2s, 4s, 8s, ... capped at 60s), 6 attempts.
# Errors that no retry can fix fail at once.
RETRY = RetryPolicy(initial_interval=timedelta(seconds=2), backoff_coefficient=2.0,
                    maximum_interval=timedelta(seconds=60), maximum_attempts=6,
                    non_retryable_error_types=["AuthenticationError", "BadRequestError"])


def workflow_id(commit: str) -> str:
    # One workflow per commit: starting the same review twice is refused
    # while the first is still running.
    return f"review-{commit}"


@workflow.defn
class ReviewWorkflow:
    def __init__(self) -> None:
        self.status = "started"
        self.approval: Approval | None = None

    @workflow.signal
    def approve(self, approval: Approval) -> None:
        if approval.decision in DECISIONS:  # anything else is not a decision
            self.approval = approval
        else:
            workflow.logger.warning(f"ignoring unknown decision {approval.decision!r}")

    @workflow.query
    def current_status(self) -> str:
        return self.status

    @workflow.run
    async def run(self, request: ReviewRequest) -> dict:
        self.status = "planning"
        plan = await workflow.execute_activity(
            plan_activity, request, start_to_close_timeout=timedelta(minutes=5), retry_policy=RETRY)

        self.status = "reviewing"  # Topic 31: specialists in parallel
        outcomes = await asyncio.gather(*[
            workflow.execute_activity(
                specialist_activity, SpecialistTask(name, request.commit, plan["briefs"][name],
                                                  request.trace_context, request.review_key),
                start_to_close_timeout=timedelta(minutes=10),
                heartbeat_timeout=timedelta(seconds=30), retry_policy=RETRY)
            for name in plan["specialists"]], return_exceptions=True)
        results = [self.as_result(name, outcome) for name, outcome in zip(plan["specialists"], outcomes)]

        self.status = "verifying"
        report = await workflow.execute_activity(
            verify_and_merge_activity, VerifyTask(request.commit, plan, results, request.trace_context,
                                  request.review_key),
            start_to_close_timeout=timedelta(minutes=10), retry_policy=RETRY)

        if report["max_severity"] in BLOCKING:
            report["approval"] = await self.wait_for_approval(request)
        self.status = "done"
        return report

    @staticmethod
    def as_result(name: str, outcome: object) -> dict:
        """A specialist that failed after all retries is incomplete, not fatal."""
        if isinstance(outcome, asyncio.CancelledError):
            raise outcome
        if isinstance(outcome, BaseException):
            cause = getattr(outcome, "cause", None) or outcome
            return {"specialist": name, "stop_reason": "activity_failed", "report": None,
                    "tokens": 0, "detail": f"{type(cause).__name__}: {cause}"}
        return outcome

    async def wait_for_approval(self, request: ReviewRequest) -> dict:
        # Topic 34: a human decides on high/critical findings, and silence
        # never approves. No answer in time is recorded as a block.
        self.status = "awaiting_approval"
        try:
            await workflow.wait_condition(lambda: self.approval is not None,
                                          timeout=timedelta(seconds=request.approval_timeout_seconds))
        except asyncio.TimeoutError:
            return {"decision": "block", "by": "timeout", "at": workflow.now().isoformat(),
                    "note": "no decision before the approval timeout"}
        return {**asdict(self.approval), "at": workflow.now().isoformat()}
