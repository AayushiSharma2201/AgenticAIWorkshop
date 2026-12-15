"""Chapter 3, Topic 30: watch exponential backoff between retries.

No API key. Needs a Temporal dev server:

  Terminal 1:  temporal server start-dev
  Terminal 2:  python -m demos.ch3.d03_retry_backoff

Watch for: the activity fails on attempts 1-3 and succeeds on attempt 4.
The gaps between attempts grow about 2s, 4s, 8s: the same RetryPolicy the
review workflow uses (initial 2s, coefficient 2.0, capped at 60s).
"""

import asyncio
import os
import time
from datetime import datetime, timedelta

from temporalio import activity, workflow
from temporalio.client import Client
from temporalio.worker import Worker

from reviewer.temporal.workflow import RETRY

FAILURES = 3
_last: list[float] = []


@activity.defn
async def flaky_call() -> str:
    attempt, now = activity.info().attempt, time.monotonic()
    gap = f"(+{now - _last[-1]:.1f}s)" if _last else ""
    _last.append(now)
    outcome = "fails" if attempt <= FAILURES else "succeeds"
    print(f"[{datetime.now():%H:%M:%S.%f}"[:-3] + f"] attempt {attempt} {gap:>8} {outcome}", flush=True)
    if attempt <= FAILURES:
        raise RuntimeError(f"pretend 503 on attempt {attempt}")
    return f"succeeded on attempt {attempt}"


@workflow.defn
class FlakyWorkflow:
    @workflow.run
    async def run(self) -> str:
        return await workflow.execute_activity(flaky_call, start_to_close_timeout=timedelta(seconds=10),
                                               retry_policy=RETRY)


async def run_demo(client: Client) -> str:
    _last.clear()
    async with Worker(client, task_queue="ch3-backoff", workflows=[FlakyWorkflow], activities=[flaky_call]):
        return await client.execute_workflow(FlakyWorkflow.run, id=f"ch3-backoff-{int(time.time())}",
                                             task_queue="ch3-backoff")


async def main() -> None:
    client = await Client.connect(os.environ.get("TEMPORAL_ADDRESS", "localhost:7233"))
    print(f"Retry policy: first retry after {RETRY.initial_interval.total_seconds():.0f}s, "
          f"x{RETRY.backoff_coefficient} each time\n")
    print(f"\nResult: {await run_demo(client)}")


if __name__ == "__main__":
    asyncio.run(main())
