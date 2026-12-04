"""A Harbor job plugin that writes each trial's lifecycle as NDJSON, one line per phase.

    harbor run --plugin harbor_ext.live_plugin:LifecyclePlugin --pk path=/abs/job.events.ndjson

The worker tails the file and relays the lines; trial files are still read only after a phase has
ended. Harbor awaits a hook without catching what it raises, so nothing here may raise: a monitor
that cannot write must never cost a trial.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, override

from harbor.job import Job
from harbor.models.job.plugin import BaseJobPlugin
from harbor.models.job.result import JobResult
from harbor.trial.hooks import TrialEvent, TrialHookEvent

log = logging.getLogger(__name__)


class LifecyclePlugin(BaseJobPlugin):
    def __init__(self, path: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._path = Path(path)

    @override
    async def on_job_start(self, job: Job) -> None:
        for event in TrialEvent:
            job.add_hook(event, self._write)

    @override
    async def on_job_end(self, job_result: JobResult) -> None:
        pass

    async def _write(self, event: TrialHookEvent) -> None:
        try:
            line = json.dumps(
                {"event": event.event.value, "trial": event.trial_name, "at": event.timestamp.isoformat()}
            )
            with self._path.open("a", encoding="utf-8") as output:
                output.write(line + "\n")
        except Exception:
            log.warning("could not write lifecycle event %s", event.event.value, exc_info=True)
