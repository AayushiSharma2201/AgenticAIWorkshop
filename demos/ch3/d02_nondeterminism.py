"""Chapter 3, Topic 28: why workflow code must be deterministic.

No API key and no server: it uses Temporal's test server, which the SDK
downloads the first time (needs internet once).
Run: python -m demos.ch3.d02_nondeterminism

Watch for: the buggy workflow decides how many activities to run with
random.randint. Replaying its recorded history (what a restarted worker
does) makes a NEW random choice, which often no longer matches the history:
Temporal stops with a NondeterminismError. The fixed workflow uses
workflow.random(), which is seeded from the history and replays identically.
"""

import asyncio
import logging
import random
import re
from datetime import timedelta

from temporalio import activity, workflow
from temporalio.runtime import LoggingConfig, Runtime, TelemetryConfig, TelemetryFilter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, UnsandboxedWorkflowRunner, Worker

REPLAYS = 8
# Keep Temporal's own warnings off the projector; the demo prints what matters.
QUIET = Runtime(telemetry=TelemetryConfig(logging=LoggingConfig(
    filter=TelemetryFilter(core_level="ERROR", other_level="ERROR"))))
logging.getLogger("temporalio").setLevel(logging.ERROR)


@activity.defn
async def check_file(n: int) -> str:
    return f"checked file {n}"


async def check_some_files(count: int) -> int:
    for n in range(count):
        await workflow.execute_activity(check_file, n, start_to_close_timeout=timedelta(seconds=10))
    return count


@workflow.defn
class BuggySampler:
    @workflow.run
    async def run(self) -> int:
        return await check_some_files(random.randint(1, 3))  # BUG: a new value on every replay


@workflow.defn
class FixedSampler:
    @workflow.run
    async def run(self) -> int:
        return await check_some_files(workflow.random().randint(1, 3))  # same value on replay


def explain(exc: Exception) -> str:
    found = re.search(r"Nondeterminism error: ([^\"]+?)\"", str(exc))
    return found.group(1)[:90] if found else str(exc)[:90]


async def record_and_replay(env, cls, sandboxed: bool) -> None:
    # The SDK's sandbox would stop BuggySampler on its first run, so for it we
    # switch the sandbox off to show what happens on replay.
    runner = {} if sandboxed else {"workflow_runner": UnsandboxedWorkflowRunner()}
    async with Worker(env.client, task_queue="ch3-nd", workflows=[cls], activities=[check_file], **runner):
        handle = await env.client.start_workflow(cls.run, id=f"nd-{cls.__name__}", task_queue="ch3-nd")
        count = await handle.result()
        history = await handle.fetch_history()
    print(f"\n{cls.__name__}: the real run checked {count} file(s); history has "
          f"{len(history.events)} events. Replaying it {REPLAYS} times:")
    for i in range(1, REPLAYS + 1):
        try:
            await Replayer(workflows=[cls], runtime=QUIET, **runner).replay_workflow(history)
            print(f"  replay {i}: OK, same decisions as the history")
        except Exception as exc:
            print(f"  replay {i}: {type(exc).__name__}: {explain(exc)}")


async def main() -> None:
    async with await WorkflowEnvironment.start_time_skipping(runtime=QUIET) as env:
        await record_and_replay(env, BuggySampler, sandboxed=False)
        await record_and_replay(env, FixedSampler, sandboxed=True)
    print("\nIn plain words: Temporal rebuilds a workflow by re-running its code against the "
          "history.\nIf the code makes a different choice the second time, the history no "
          "longer fits, so\nTemporal stops rather than guess. Randomness, the clock and I/O "
          "belong in activities,\nor must come from workflow.random() / workflow.now(), which "
          "replay the same values.\nThe SDK's sandbox catches most of these early: with it on, "
          "BuggySampler fails at once with\n\"Cannot access random.randint.__call__ from inside "
          "a workflow\" (RestrictedWorkflowAccessError).")


if __name__ == "__main__":
    asyncio.run(main())
