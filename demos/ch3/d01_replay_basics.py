"""Chapter 3, Topic 26: a crashed worker resumes; finished activities do not run again.

No API key. Needs a Temporal dev server and three terminals:

  Terminal 1:  temporal server start-dev
  Terminal 2:  python -m demos.ch3.d01_replay_basics worker
  Terminal 3:  python -m demos.ch3.d01_replay_basics start

Then, while terminal 2 shows "activity 2 ... working", press Ctrl-C in
terminal 2 to kill the worker. Wait a few seconds and start it again:

  Terminal 2:  python -m demos.ch3.d01_replay_basics worker

Watch for: activity 1 is NOT printed again (its result is in the history).
About 3 seconds after the kill (the heartbeat timeout), activity 2 starts
over with attempt=2, then activity 3 runs, and terminal 3
prints all three results. The event history is at http://localhost:8233.
"""

import asyncio
import os
import signal
import sys
import time
from datetime import datetime, timedelta

from temporalio import activity, workflow
from temporalio.client import Client
from temporalio.common import RetryPolicy
from temporalio.worker import Worker

TASK_QUEUE = "ch3-demos"
SECONDS = 8


@activity.defn
async def slow_step(n: int) -> str:
    attempt = activity.info().attempt
    print(f"[{datetime.now():%H:%M:%S}] activity {n} attempt={attempt}: started", flush=True)
    for second in range(1, SECONDS + 1):
        await asyncio.sleep(1)
        activity.heartbeat(second)  # lets Temporal notice a dead worker within 3s
        print(f"    activity {n}: working {second}/{SECONDS}", flush=True)
    print(f"[{datetime.now():%H:%M:%S}] activity {n} attempt={attempt}: done", flush=True)
    return f"activity {n} finished on attempt {attempt}"


@workflow.defn
class ThreeSteps:
    @workflow.run
    async def run(self) -> list[str]:
        results = []
        for n in (1, 2, 3):
            results.append(await workflow.execute_activity(
                slow_step, n, start_to_close_timeout=timedelta(seconds=60),
                heartbeat_timeout=timedelta(seconds=3),
                retry_policy=RetryPolicy(initial_interval=timedelta(seconds=1))))
        return results


async def main(mode: str) -> None:
    client = await Client.connect(os.environ.get("TEMPORAL_ADDRESS", "localhost:7233"))
    if mode == "worker":
        # Ctrl-C exits at once, like a crash, instead of shutting down politely.
        signal.signal(signal.SIGINT, lambda *_: (print("\nWorker killed. Start it again to resume."),
                                                 os._exit(130)))
        print(f"Worker on {TASK_QUEUE!r}. Ctrl-C during activity 2 to simulate a crash.")
        await Worker(client, task_queue=TASK_QUEUE, workflows=[ThreeSteps], activities=[slow_step]).run()
    else:
        workflow_id = f"ch3-three-steps-{int(time.time())}"
        print(f"Started {workflow_id}; waiting (kill and restart the worker meanwhile)...")
        for line in await client.execute_workflow(ThreeSteps.run, id=workflow_id, task_queue=TASK_QUEUE):
            print("  " + line)


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("worker", "start"):
        sys.exit("usage: python -m demos.ch3.d01_replay_basics worker|start")
    asyncio.run(main(sys.argv[1]))
